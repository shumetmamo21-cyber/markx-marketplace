"""Finding products (blueprint D.8, F.7, C-02, C-03; D-052).

One box takes Amharic script, Amharic in Latin letters and English. The
query is normalised exactly as documents are; what its words mean, and how they
meet the goods, stands in `matching.py` and `words.py` (D-169).

Ranking: the goods that were asked for before another kind; then how much of
what stands around them is there; then how well the words are met; then in stock,
a fresh price, the best seller's level, the lowest price and popularity (F.7 step 6).
Results are products, never listings. Every first-page query is logged with its count.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Integer,
    Select,
    Text,
    and_,
    case,
    exists,
    false,
    func,
    literal,
    or_,
    select,
)
from sqlalchemy.dialects.postgresql import aggregate_order_by, distinct_on
from sqlalchemy.orm import Session, aliased

from markx.catalog import visibility
from markx.catalog.models import (
    Brand,
    Category,
    Product,
    ProductTranslation,
    ProductVariant,
)
from markx.core import settings_store, shell
from markx.core.errors import NotFound, ValidationFailed
from markx.core.ethiopic import detect_script, normalize_text, other_language
from markx.delivery import ways
from markx.delivery.ways import Place
from markx.images.selectors import first_thumbnails
from markx.offers.models import Inventory, Offer, OfferStatus
from markx.reviews.selectors import card_ratings
from markx.saying_no import hidden
from markx.search import matching
from markx.search.models import SearchDocument, SearchQuery
from markx.sellers import opening
from markx.sellers.hours import NOBODY_KNOWS
from markx.sellers.models import Seller, SellerStatus, Store
from markx.trust.models import RatingSummary

Sort = Literal["relevance", "price", "freshness", "total", "newest"]

MAX_QUERY_LENGTH = 100
MAX_WORDS = 8
# How many products a row of the home page has (PROVISIONAL P-123-1, D-123):
# twelve fill a wide screen's lines of six, of four, of three and of two.
SHELF_SIZE = 12
# word_similarity() at or above this counts as a typo-level match. Chosen on
# the test catalogue; the golden set of real queries (P8) will tune it.
LETTER_MATCH = 0.45
# PROVISIONAL (P-169-2): how many goods that are near a search without a result shows.
NEAR_SHOWN = 6


def _sink_before(db: Session) -> datetime:
    """A price confirmed before this has sunk (the product page's rule, D-029)."""
    return datetime.now(UTC) - timedelta(days=settings_store.get_int(db, "offers.sink_after_days"))


def _closeness(word: str) -> Any:
    """How close one query word is to the closest stretch of the document."""
    return func.word_similarity(word, SearchDocument.search_text)


def _close_enough(word: str) -> Any:
    """`word_similarity(word, text) >= LETTER_MATCH`, written with pg_trgm's
    `<%` operator so the trigram index on `search_text` can answer it. The
    function form cannot use an index and scanned every document (D-057).
    The threshold is the session's `pg_trgm.word_similarity_threshold`,
    which `_use_letter_threshold` sets for the transaction."""
    return literal(word, type_=Text).op("<%")(SearchDocument.search_text)


def _use_letter_threshold(db: Session) -> None:
    db.execute(
        select(func.set_config("pg_trgm.word_similarity_threshold", str(LETTER_MATCH), True))
    )


def _use_word_index(db: Session) -> None:
    """The words of a search are looked up in their index. PostgreSQL takes the comparison of one
    entry with a word and all its meanings for as cheap as that of two numbers, and a page of an index
    for four times as dear as one of a table; so for a common word it went through every entry, which
    took five times as long (D-193). For this transaction it counts with what they cost here. That
    chooses the way to an answer and never the answer: every order ends with the product's id."""
    db.execute(
        select(
            func.set_config("random_page_cost", "1.1", True),
            func.set_config("cpu_operator_cost", "0.01", True),
        )
    )


def _category_path(db: Session, slug: str | None) -> str | None:
    if slug is None:
        return None
    path = db.scalar(select(Category.path).where(Category.slug == slug, Category.is_active))
    if path is None:
        raise NotFound("category_not_found", "That category was not found.")
    return path


def _brand_id(db: Session, slug: str | None) -> uuid.UUID | None:
    if slug is None:
        return None
    found = db.scalar(select(Brand.id).where(Brand.slug == slug))
    if found is None:
        raise NotFound("brand_not_found", "That brand was not found.")
    return found


def _offered(db: Session, *columns: Any) -> Select[Any]:
    """The offers a buyer may see now, exactly those the product page lists
    (D-029): active, on an active version, from a trading shop verified to
    the publishing level whose new orders are not paused (D-116)."""
    return (
        select(*columns)
        .select_from(Offer)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .join(Seller, Seller.id == Offer.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(
            Offer.status == OfferStatus.ACTIVE,
            Seller.status == SellerStatus.ACTIVE,
            Seller.bill_paused_at.is_(None),
            Seller.verification_level >= settings_store.get_int(db, "sellers.min_level_to_publish"),
            ProductVariant.is_active,
            shell.only_sold_here(Offer.digital_delivery.is_not(None)),
            hidden.not_hidden(db, Seller.id),
        )
    )


def _has(db: Session, *which: Any) -> Any:
    """Whether somebody offers this document's product to whoever looks: the document itself is the same for
    everybody, and counts the shops too that this person has hidden (D-216)."""
    return (
        _offered(db, Offer.id)
        .where(ProductVariant.product_id == SearchDocument.product_id, *which)
        .correlate(SearchDocument)
        .exists()
    )


def _on_sale_now(db: Session) -> Any:
    return _has(db, _can_be_ordered()) if hidden.seen(db).shops else SearchDocument.in_stock


def _can_be_ordered() -> Any:
    """In stock, or needing none: made to order (D-114) or digital (D-115); and its shop takes
    orders now (D-171)."""
    return and_(_is_there(), opening.takes_orders())


def _is_there() -> Any:
    return or_(
        Inventory.on_hand - Inventory.reserved > 0,
        Offer.made_to_order_days.is_not(None),
        Offer.digital_delivery.is_not(None),
    )


def _shop(db: Session, slug: str) -> tuple[uuid.UUID, str]:
    """The shop in which somebody searches (D-193), and its name: one with a page."""
    found = db.execute(
        select(Seller.id, Store.name)
        .join(Store, Store.seller_id == Seller.id)
        .where(Store.slug == slug, Seller.status == SellerStatus.ACTIVE)
    ).one_or_none()
    if found is None or hidden.hides_shop(db, found[0]):
        raise NotFound("store_not_found", "That store was not found.")
    return found[0], found[1]


def _asked_of_an_offer(
    condition: str | None, min_level: int | None, shop: uuid.UUID | None = None
) -> list[Any]:
    """The buyer's choices that one offer either meets or does not (D-123).
    With "Used" chosen, the price, the shop and the total to the door are
    those of a used one, never a new one's."""
    wanted: list[Any] = []
    if condition is not None:
        wanted.append(Offer.condition == condition)
    if min_level is not None:
        wanted.append(Seller.verification_level >= min_level)
    if shop is not None:
        wanted.append(Offer.seller_id == shop)
    return wanted


def _to_the_door(
    db: Session,
    way: Any,
    max_hours: int | None,
    wanted: Sequence[Any],
    *columns: Any,
) -> Select[Any]:
    """Every way to have something brought to one place: an offer that can be
    ordered, with one way of its shop there (`delivery.ways`). PROVISIONAL (P-107-1, D-107):
    collection at the shop is not delivery to the door. With `max_hours`,
    only what is promised within that many hours counts."""
    statement = (
        _offered(db, *columns).join(way, ways.carries(way)).where(_can_be_ordered(), *wanted)
    )
    if max_hours is not None:
        statement = statement.where(way.c.hours <= max_hours)
    return statement


def _cheapest_there(db: Session, way: Any) -> tuple[Any, ...]:
    """The order of the ways there (`_to_the_door`): the cheapest total, then
    the faster one, then as the product page orders its offers."""
    return (Offer.price_santim + way.c.fee, way.c.hours, *_product_page_order(db))


def _fetched_there(db: Session, place: Place, wanted: Sequence[Any]) -> Any:
    """The products that a shop in the buyer's own town hands over at its counter (D-180)."""
    return (
        _offered(db, ProductVariant.product_id.label("product_id"))
        .where(
            Seller.town_id == place.town.id if not place.town.is_other else false(),
            ways.collected(db),
            _can_be_ordered(),
            *wanted,
        )
        .distinct()
        .subquery("fetched_there")
    )


def _digital(db: Session) -> Any:
    """What comes by no road, and so to everybody."""
    return (
        _offered(db, Offer.id)
        .where(
            ProductVariant.product_id == SearchDocument.product_id,
            Offer.digital_delivery.is_not(None),
        )
        .correlate(SearchDocument)
        .exists()
    )


def _how_near(
    db: Session, statement: Select[Any], place: Place, delivered: Any, wanted: Sequence[Any]
) -> tuple[Select[Any], Any]:
    """The statement with the order of the places joined to it: 2 for what comes to the buyer, 1 for
    what can be fetched in the same town, 0 for what cannot be had there. What nobody sends there is
    found all the same, and stands after what comes (D-180). `delivered` is joined already."""
    fetched = _fetched_there(db, place, wanted)
    near = case(
        (or_(delivered.c.product_id.is_not(None), _digital(db)), 2),
        (fetched.c.product_id.is_not(None), 1),
        else_=0,
    )
    return (
        statement.join(fetched, fetched.c.product_id == SearchDocument.product_id, isouter=True),
        near,
    )


def _delivered(db: Session, place: Place, max_hours: int | None, wanted: Sequence[Any]) -> Any:
    """Per product, the cheapest total to the buyer's place and the
    fastest promised delivery there (C-03; D-107). Computed on every read,
    never stored, from exactly the offers the product page lists. A total is
    the offer's price plus the fee of one delivery method; the cheapest pair
    is the product page's own total (`offers.selectors.product_offers`). With
    `max_hours` the total is the cheapest way to have it within that time.
    `price` is that of the offer whose total it is (D-123)."""
    way = ways.ways(db, place)
    prices = func.array_agg(
        aggregate_order_by(Offer.price_santim, *_cheapest_there(db, way)), type_=ARRAY(BigInteger)
    )
    return (
        _to_the_door(
            db, way, max_hours, wanted,
            ProductVariant.product_id.label("product_id"),
            func.min(Offer.price_santim + way.c.fee).label("total"),
            func.min(way.c.hours).label("hours"),
            prices[1].label("price"),
        )
        .group_by(ProductVariant.product_id)
        .subquery("delivered")
    )  # fmt: skip


def _first_offered(shop: uuid.UUID | None = None) -> Any:
    """Per product, when a shop first offered it (D-123): from then on a buyer
    could buy it here. Not when staff wrote its page: that may lie waiting for
    months before anyone sells it. `shop`: when this one did."""
    return (
        select(
            ProductVariant.product_id.label("product_id"),
            func.min(Offer.created_at).label("at"),
        )
        .select_from(Offer)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(*([Offer.seller_id == shop] if shop is not None else []))
        .group_by(ProductVariant.product_id)
        .subquery("first_offered")
    )


def _is_digital(product_id: Any) -> Any:
    return exists().where(
        ProductVariant.product_id == product_id,
        Offer.variant_id == ProductVariant.id,
        Offer.digital_delivery.is_not(None),
    )


def _public_documents(db: Session) -> Select[Any]:
    """Documents of products a buyer may see right now. The document says so
    already, but it is rebuilt by the worker a little after a change; the
    product's own status and its photo (D-113) are checked at query time, so
    a product staff withdraw, or whose last photo is removed, is gone at once."""
    return (
        select(SearchDocument)
        .join(Product, Product.id == SearchDocument.product_id)
        .where(
            visibility.shown_to_buyers(),
            shell.only_sold_here(_is_digital(Product.id)),
            hidden.still_there(db, Product.id, Product.owner_seller_id),
        )
    )


def _names(db: Session, docs: list[SearchDocument], language: str) -> list[dict[str, Any]]:
    """What the search box shows while somebody types, and no more: it asks after every few
    letters (D-170)."""
    ids = [doc.product_id for doc in docs]
    slugs: dict[uuid.UUID, str] = {}
    names: dict[uuid.UUID, dict[str, str]] = {}
    for product_id, slug, lang, name in db.execute(
        select(Product.id, Product.slug, ProductTranslation.language, ProductTranslation.name)
        .join(ProductTranslation, ProductTranslation.product_id == Product.id, isouter=True)
        .where(Product.id.in_(ids))
    ):
        slugs[product_id] = slug
        names.setdefault(product_id, {})[lang] = name or ""
    other = "en" if language == "am" else "am"
    return [
        {
            "product_id": one,
            "slug": slugs[one],
            "name": names[one].get(language) or names[one].get(other, ""),
        }
        for one in ids
    ]


def _cards(
    db: Session,
    docs: list[SearchDocument],
    language: str,
    prices: dict[uuid.UUID, tuple[int | None, bool]] | None = None,
) -> list[dict[str, Any]]:
    """The product card used everywhere (D.9): name, "from" price, sellers,
    best seller level, freshness. `prices`: the lowest price of the offers
    the buyer asked for (`_asked_of_an_offer`), in place of the lowest of all, and
    whether one of them can be ordered now."""
    if not docs:
        return []
    ids = [doc.product_id for doc in docs]
    names: dict[uuid.UUID, dict[str, str]] = {}
    for product_id, lang, name in db.execute(
        select(
            ProductTranslation.product_id, ProductTranslation.language, ProductTranslation.name
        ).where(ProductTranslation.product_id.in_(ids))
    ).all():
        names.setdefault(product_id, {})[lang] = name
    products = {p.id: p for p in db.scalars(select(Product).where(Product.id.in_(ids)))}
    brand_ids = {doc.brand_id for doc in docs if doc.brand_id}
    brands = dict(
        db.execute(select(Brand.id, Brand.name).where(Brand.id.in_(brand_ids))).all()
    ) if brand_ids else {}  # fmt: skip
    other = "en" if language == "am" else "am"
    sink_before = _sink_before(db)
    thumbs = first_thumbnails(db, ids)
    facts = _facts_for_this_person(db, ids)
    return [
        {
            "product_id": doc.product_id,
            "slug": products[doc.product_id].slug,
            "name": names.get(doc.product_id, {}).get(language)
            or names.get(doc.product_id, {}).get(other, ""),
            "brand": brands.get(doc.brand_id) if doc.brand_id else None,
            "category_path": doc.category_path,
            "min_price_santim": doc.min_price_santim
            if prices is None
            else prices[doc.product_id][0],
            "offer_count": doc.offer_count,
            "seller_count": doc.seller_count,
            "best_seller_level": doc.best_seller_level,
            "in_stock": doc.in_stock if prices is None else prices[doc.product_id][1],
            "price_is_fresh": doc.freshest_price_at is not None
            and doc.freshest_price_at >= sink_before,
            "thumb_url": thumbs.get(doc.product_id),
        }
        | (facts.get(doc.product_id, {}) if facts is not None else {})
        | (
            {"min_price_santim": prices[doc.product_id][0], "in_stock": prices[doc.product_id][1]}
            if prices is not None
            else {}
        )
        for doc in docs
    ]


def _facts_for_this_person(
    db: Session, ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]] | None:
    """The numbers of a card without the shops that this person has hidden; None: nobody is hidden, and
    those of the document hold."""
    if not hidden.seen(db).shops:
        return None
    nothing = {
        "min_price_santim": None, "offer_count": 0, "seller_count": 0, "best_seller_level": 0,
        "in_stock": False, "price_is_fresh": False,
    }  # fmt: skip
    found = {
        row.product_id: {
            "min_price_santim": row.lowest, "offer_count": row.offers, "seller_count": row.shops,
            "best_seller_level": row.level or 0, "in_stock": bool(row.now),
            "price_is_fresh": bool(row.fresh),
        }
        for row in db.execute(
            _offered(
                db, ProductVariant.product_id.label("product_id"),
                func.coalesce(
                    func.min(case((_can_be_ordered(), Offer.price_santim))),
                    func.min(case((_is_there(), Offer.price_santim))),
                ).label("lowest"),
                func.count(Offer.id).label("offers"),
                func.count(func.distinct(Seller.id)).label("shops"),
                func.max(Seller.verification_level).label("level"),
                func.bool_or(_can_be_ordered()).label("now"),
                func.bool_or(Offer.price_confirmed_at >= _sink_before(db)).label("fresh"),
            )
            .where(ProductVariant.product_id.in_(ids))
            .group_by(ProductVariant.product_id)
        )
    }  # fmt: skip
    return {one: found.get(one, nothing) for one in ids}


def _product_page_order(db: Session) -> tuple[Any, ...]:
    """Offers that cost the same stand in the product page's order (D.7): a
    price confirmed lately before one that has sunk, the higher seller level,
    the price confirmed last."""
    return (
        (Offer.price_confirmed_at >= _sink_before(db)).desc(),
        Seller.verification_level.desc(),
        Offer.price_confirmed_at.desc(),
        Offer.id,
    )


def card_facts(
    db: Session,
    cards: list[dict[str, Any]],
    *,
    condition: str | None = None,
    min_level: int | None = None,
    place: Place | None = None,
    max_hours: int | None = None,
    shop: uuid.UUID | None = None,
) -> list[dict[str, Any]]:
    """What the cards say beside themselves (D-123): each product once, in the
    cards' order, with one offer's own price, shop, level and age, never the
    best of each from different shops, and the product's rating.

    That offer is, among those the buyer asked for, one that can be ordered
    before one that is sold out, then the lowest price. With a zone it is the
    one that costs least brought to the door there, whose total `_delivered`
    gives: a lower price that nobody brings there would stand beside another
    shop's total, or another version's. All of it is read now: the search
    document is rebuilt a little after a change, and a card must not say one
    shop's name beside another's price."""
    product_ids = list(dict.fromkeys(card["product_id"] for card in cards))
    if not product_ids:
        return []
    wanted = _asked_of_an_offer(condition, min_level, shop)
    of_these = ProductVariant.product_id.in_(product_ids)
    one_each = distinct_on(ProductVariant.product_id)
    price = case((_can_be_ordered(), Offer.price_santim))
    # What a card says of its one offer. Of a shop that is away also its price, and when it takes
    # orders again (D-171).
    offer_facts = (
        ProductVariant.product_id,
        Offer.variant_id,
        case((_is_there(), Offer.price_santim)).label("price"),
        opening.takes_orders().label("takes_orders"),
        Seller.orders_from,
        (Offer.price_confirmed_at >= _sink_before(db)).label("fresh"),
        Offer.digital_delivery.is_not(None).label("digital"),
        Store.slug,
        Store.name,
        Seller.verification_level.label("level"),
        ways.collected(db).label("fetched"),
        (Seller.town_id == place.town.id if place and not place.town.is_other else false()).label(
            "same_town"
        ),
    )
    # Where it can be ordered now, and between which prices.
    shops = {
        row.product_id: row
        for row in db.execute(
            _offered(
                db,
                ProductVariant.product_id,
                func.count(case((_can_be_ordered(), Offer.seller_id)).distinct()).label(
                    "open_shops"
                ),
                func.min(price).label("lowest"),
                func.max(price).label("highest"),
                # Also while its shop takes no orders (D-171).
                func.max(case((_is_there(), Offer.price_santim))).label("dearest"),
            )
            .where(of_these, *wanted)
            .group_by(ProductVariant.product_id)
        )
    }
    shown = {
        row.product_id: row
        for row in db.execute(
            _offered(db, *offer_facts)
            .where(of_these, *wanted)
            .order_by(
                ProductVariant.product_id,
                _can_be_ordered().desc(),
                # Before what can be had nowhere near, what the buyer can fetch (D-180).
                *(
                    [and_(Seller.town_id == place.town.id, ways.collected(db)).desc()]
                    if place and not place.town.is_other
                    else []
                ),
                Offer.price_santim,
                *_product_page_order(db),
            )
            .ext(one_each)
        )
    }
    # The version each product's own page opens with: the first that can be
    # ordered now, or the first of all.
    version = aliased(ProductVariant)
    on_offer = (
        _offered(db, Offer.id)
        .where(Offer.variant_id == version.id, _can_be_ordered())
        .correlate(version)
        .exists()
    )
    opens_with = dict(
        db.execute(
            select(version.product_id, version.id)
            .where(version.product_id.in_(product_ids), version.is_active)
            .order_by(version.product_id, on_offer.desc(), version.position, version.id)
            .ext(distinct_on(version.product_id))
        ).all()
    )
    # Of a product in several sizes the buyer says which (D-209): its link names none. And what each is
    # sold by (D-215).
    to_choose: set[uuid.UUID] = set()
    unit_of: dict[uuid.UUID, str] = {}
    for product_id, unit, in_sizes in db.execute(
        select(Product.id, Product.unit, Product.choices.is_not(None)).where(
            Product.id.in_(product_ids)
        )
    ):
        unit_of[product_id] = unit
        if in_sizes:
            to_choose.add(product_id)
    to_the_door: dict[uuid.UUID, Any] = {}
    if place is not None:
        way = ways.ways(db, place)
        to_the_door = {
            row.product_id: row
            for row in db.execute(
                _to_the_door(
                    db, way, max_hours, wanted,
                    *offer_facts, way.c.hours.label("hours"), way.c.fee.label("fee"),
                )
                .where(of_these)
                .order_by(ProductVariant.product_id, *_cheapest_there(db, way))
                .ext(one_each)
            )
        }  # fmt: skip
    ratings = card_ratings(db, product_ids)
    facts = []
    for product_id in product_ids:
        sold, door = shops.get(product_id), to_the_door.get(product_id)
        offer = door or shown.get(product_id)
        average, count = ratings.get(product_id, (None, 0))
        facts.append(
            {
                "product_id": product_id,
                "price_santim": offer.price if offer else None,
                "unit": unit_of.get(product_id, "piece"),
                "prices_differ": bool(
                    offer
                    and sold
                    and offer.price is not None
                    and sold.lowest == offer.price < sold.highest
                ),
                "price_from": bool(
                    product_id in to_choose
                    and offer
                    and sold
                    and offer.price is not None
                    and sold.dearest is not None
                    and offer.price < sold.dearest
                ),
                "price_is_fresh": bool(offer and offer.price is not None and offer.fresh),
                "takes_orders": bool(offer is None or offer.price is None or offer.takes_orders),
                "orders_from": offer.orders_from
                if offer and not offer.takes_orders and offer.orders_from < NOBODY_KNOWS
                else None,
                "store_slug": offer.slug if offer else None,
                "store_name": offer.name if offer else None,
                "store_level": offer.level if offer else 0,
                "other_shops": max(sold.open_shops - 1, 0) if sold else 0,
                "variant_id": offer.variant_id
                if offer
                and offer.variant_id != opens_with.get(product_id)
                and product_id not in to_choose
                else None,
                "is_digital": bool(offer and offer.digital),
                "door_fee_santim": door.fee if door else None,
                "door_hours": door.hours if door else None,
                # Where the buyer's place is known, and nobody brings it there (D-180).
                "fetch_there": bool(
                    place and not door and offer and offer.fetched and offer.same_town
                ),
                "not_sent_there": bool(
                    place
                    and not door
                    and offer
                    and not offer.digital
                    and not (offer.fetched and offer.same_town)
                ),
                "rating_average": average,
                "rating_count": count,
            }
        )
    return facts


def _without_words(db: Session) -> tuple[Any, ...]:
    """The order of all products where nobody typed a word: what can be ordered now, then the
    most sold (P-123-2), as in the row "Popular"."""
    return (
        _on_sale_now(db).desc(),
        SearchDocument.popularity.desc(),
        SearchDocument.seller_count.desc(),
        (SearchDocument.freshest_price_at >= _sink_before(db)).desc().nulls_last(),
        SearchDocument.best_seller_level.desc(),
        SearchDocument.min_price_santim.asc().nulls_last(),
        SearchDocument.product_id,
    )


def _in_turn(rows: dict[str, list[SearchDocument]]) -> dict[str, list[SearchDocument]]:
    """While MarkX has few goods each stands in one row only (D-169; PROVISIONAL P-169-3). The
    rows choose in turn, so that each begins with its own best."""
    out: dict[str, list[SearchDocument]] = {name: [] for name in rows}
    taken: set[uuid.UUID] = set()
    waiting = {name: iter(found) for name, found in rows.items()}
    while waiting:
        for name in tuple(waiting):
            doc = next((one for one in waiting[name] if one.product_id not in taken), None)
            if doc is None:
                del waiting[name]
            else:
                taken.add(doc.product_id)
                out[name].append(doc)
    return out


def _rows(db: Session, place: Place | None = None) -> dict[str, Select[Any]]:
    """What stands in each row of the home page (`shelves`), its best first; where the buyer's place
    is known, what comes there before the rest."""
    sink_before = _sink_before(db)
    fresh = SearchDocument.freshest_price_at >= sink_before
    in_stock = _public_documents(db).where(_on_sale_now(db))
    if place is not None:
        in_stock, near = _nearest_first(db, in_stock, place)
        in_stock = in_stock.order_by(near.desc())
    first_offered = _first_offered()
    confirmed_lately = (
        _offered(db, Offer.id)
        .where(
            ProductVariant.product_id == SearchDocument.product_id,
            Offer.price_santim == SearchDocument.min_price_santim,
            Offer.price_confirmed_at >= sink_before,
            _can_be_ordered(),
        )
        .correlate(SearchDocument)
        .exists()
    )
    return {
        "popular": in_stock.order_by(
            SearchDocument.popularity.desc(),
            SearchDocument.seller_count.desc(),
            fresh.desc().nulls_last(),
            SearchDocument.best_seller_level.desc(),
            SearchDocument.min_price_santim.asc().nulls_last(),
            SearchDocument.product_id,
        ),
        "newest": in_stock.join(
            first_offered, first_offered.c.product_id == SearchDocument.product_id
        ).order_by(first_offered.c.at.desc(), SearchDocument.product_id.desc()),
        "best_prices": in_stock.where(confirmed_lately).order_by(
            SearchDocument.min_price_santim.asc().nulls_last(),
            SearchDocument.popularity.desc(),
            SearchDocument.product_id,
        ),
    }


def _nearest_first(
    db: Session, statement: Select[Any], place: Place, wanted: Sequence[Any] = ()
) -> tuple[Select[Any], Any]:
    delivered = _delivered(db, place, None, wanted)
    statement = statement.join(
        delivered, delivered.c.product_id == SearchDocument.product_id, isouter=True
    )
    return _how_near(db, statement, place, delivered, wanted)


def shelves(db: Session, language: str, *, once: bool = False) -> dict[str, Any]:
    """The home page's rows (D-123), each of products that can be ordered now:

    - popular: the most sold first (completed orders); where as many were
      sold, the one that more shops sell (PROVISIONAL P-123-2); the order of
      a search without words, so that "See all" goes on where the row ends;
    - newest: the product that a shop first offered last (PROVISIONAL
      P-123-5);
    - best prices: the lowest price first, where the shop that asks it has
      confirmed it lately (PROVISIONAL P-123-3: a price that has sunk is not
      called a best one, and another shop's fresh price does not refresh it).

    `once`: while there are few goods, each in one row only (`_in_turn`).

    One call instead of three searches: many phones share one network
    address here, and the search limit counts per address (D-059)."""
    rows = _rows(db)
    few = len(rows) * SHELF_SIZE
    docs = {
        name: list(db.scalars(statement.limit(few if once else SHELF_SIZE)))
        for name, statement in rows.items()
    }
    if once and len(docs["popular"]) < few:
        docs = _in_turn(docs)
    cards = {name: _cards(db, found[:SHELF_SIZE], language) for name, found in docs.items()}
    return {**cards, "on_cards": card_facts(db, [card for row in cards.values() for card in row])}


def home(db: Session, language: str, *, others: int, zone: str | None = None) -> dict[str, Any]:
    """The home page (D-179): the rows of `shelves`, then all the others, and no product twice.

    Below 36 products that can be ordered now there is one group with all of them (P-169-3), so
    that only the last line ends in a hole. For the same reason a row stands there only when it is
    full, twelve being whole lines of two, of four and of six; what a shorter one would have held
    stands among the others. `others`: how many of these are asked for, more with each "Show
    more". What nobody can order now, because it is sold out or its shop is away, stands last;
    what no shop sells is not on the page. `zone`: the buyer's place; what comes there stands
    first in every group, and the cards say what the delivery there costs (D-180).

    One question for the whole page: the limit on searches counts for each address (D-059)."""
    few = 3 * SHELF_SIZE
    place = ways.place_of(db, zone) if zone is not None else None
    docs = {name: list(db.scalars(rows.limit(few))) for name, rows in _rows(db, place).items()}
    one_group = len(docs["popular"]) < few
    if one_group:
        docs = {name: [] for name in docs}
    else:
        docs = {
            name: found[:SHELF_SIZE] if len(found) >= SHELF_SIZE else []
            for name, found in _in_turn(docs).items()
        }
    shown = [doc.product_id for found in docs.values() for doc in found]
    others_are = (
        _has(db) if hidden.seen(db).shops else SearchDocument.offer_count > 0,
        SearchDocument.product_id.not_in(shown),
    )
    rest = _public_documents(db).where(*others_are)
    # The same ones, counted (D-193).
    may_show = visibility.all_shown()
    total = db.scalar(
        select(func.count())
        .select_from(SearchDocument)
        .join(may_show, may_show.c.id == SearchDocument.product_id)
        .where(
            *others_are,
            shell.only_sold_here(_is_digital(SearchDocument.product_id)),
            hidden.still_there(
                db,
                SearchDocument.product_id,
                select(Product.owner_seller_id)
                .where(Product.id == SearchDocument.product_id)
                .scalar_subquery(),
            ),
        )
    )
    total = total or 0
    so_many = max(others, few) if one_group else others
    if place is not None:
        rest, near = _nearest_first(db, rest, place)
        rest = rest.order_by(near.desc())
    docs["others"] = list(db.scalars(rest.order_by(*_without_words(db)).limit(so_many)))
    cards = {name: _cards(db, found, language) for name, found in docs.items()}
    return {
        **cards,
        "others_total": total,
        "zone_code": place.zone.code if place is not None else None,
        "on_cards": card_facts(db, [card for row in cards.values() for card in row], place=place),
    }


def search(
    db: Session,
    query: str,
    *,
    language: str,
    category: str | None = None,
    brand: str | None = None,
    condition: str | None = None,
    min_price: int | None = None,
    max_price: int | None = None,
    min_level: int | None = None,
    min_rating: int | None = None,
    in_stock_only: bool = False,
    zone: str | None = None,
    max_delivery_hours: int | None = None,
    sort: Sort = "relevance",
    limit: int = 20,
    offset: int = 0,
    user_id: uuid.UUID | None = None,
    log: bool = True,
    names_only: bool = False,
    asked: matching.Plan | None = None,
    store: str | None = None,
) -> dict[str, Any]:
    """`store`: only what this shop offers, at its own prices, with the same words and filters
    (D-193). What it does not have is no gap in what MarkX has, so it is not written down."""
    shop, store_name = _shop(db, store) if store is not None else (None, None)
    if zone is None and (sort == "total" or max_delivery_hours is not None):
        # A total to the door and a delivery time exist only for a place
        # (C-03): never guessed for a buyer who has not said where.
        raise ValidationFailed(
            "zone_required", "Choose your delivery area to sort by total or filter by speed."
        )
    place = ways.place_of(db, zone) if zone is not None else None
    raw = query.strip()[:MAX_QUERY_LENGTH]
    normalized = " ".join(normalize_text(raw).split(" ")[:MAX_WORDS])

    statement = _public_documents(db)
    if asked is None and normalized:
        asked = matching.plan(db, normalized, typing=names_only)
    fits: Any = literal(1, Integer)
    around: Any = literal(0, Integer)
    how_well: Any = literal(0, Integer)
    exactly: Any = literal(0, Integer)
    if raw and not normalized:
        statement = statement.where(false())  # nothing but signs: nothing to look for
    if asked is not None:
        statement = statement.where(asked.is_there())
        fits, around, how_well = asked.fits(), asked.around(), asked.how_well()
        exactly = asked.is_exactly()

    path = _category_path(db, category)
    if path is not None:
        statement = statement.where(
            or_(SearchDocument.category_path == path, SearchDocument.category_path.startswith(f"{path}/"))
        )  # fmt: skip
    brand_id = _brand_id(db, brand)
    if brand_id is not None:
        statement = statement.where(SearchDocument.brand_id == brand_id)
    # The price that is compared, sorted by and shown: the product's lowest in
    # stock; with a condition or a seller level chosen, the lowest of the
    # offers that have it (D-123). Before, "New" showed and compared the price
    # of a used one, and "Level 3" that of a shop of level 1.
    wanted = _asked_of_an_offer(condition, min_level, shop)
    lowest: Any = SearchDocument.min_price_santim
    in_stock: Any = SearchDocument.in_stock
    # And so for whoever has hidden a shop: the document counts its price and its pieces too (D-216).
    of_others = bool(hidden.seen(db).shops)
    if wanted or of_others:
        asked_for = (
            _offered(
                db,
                ProductVariant.product_id.label("product_id"),
                # Of what can be ordered now; where nothing can, of what a shop has that is away
                # (D-171).
                func.coalesce(
                    func.min(case((_can_be_ordered(), Offer.price_santim))),
                    func.min(case((_is_there(), Offer.price_santim))),
                ).label("price"),
                func.bool_or(_can_be_ordered()).label("in_stock"),
            )
            # In one shop also what is sold out there, as on its own page.
            .where(
                *([] if (shop is not None or of_others) and condition is None else [_is_there()]),
                *wanted,
            )
            .group_by(ProductVariant.product_id)
            .subquery("asked_for")
        )
        lowest, in_stock = asked_for.c.price, func.coalesce(asked_for.c.in_stock, false())
        statement = statement.join(
            asked_for,
            asked_for.c.product_id == SearchDocument.product_id,
            # A condition is one of the goods in stock (`facets`); a shop of the
            # level asked for may be sold out, and stays with "Out of stock".
            isouter=condition is None and shop is None,
        )
    price = lowest
    delivered: Any = None
    near_first: tuple[Any, ...] = ()
    if place is not None:
        delivered = _delivered(db, place, max_delivery_hours, wanted)
        statement = statement.join(
            delivered,
            delivered.c.product_id == SearchDocument.product_id,
            # The speed filter keeps only what arrives in time; without it
            # every product stays, those that do not deliver there last.
            isouter=max_delivery_hours is None,
        )
        # There, the price on the card is that of the offer that costs least
        # brought to the door (`card_facts`).
        price = func.coalesce(delivered.c.price, lowest)
        statement, how_near = _how_near(db, statement, place, delivered, wanted)
        near_first = (how_near.desc(),)
    if condition is not None:
        statement = statement.where(SearchDocument.facets.contains({"condition": [condition]}))
    if min_price is not None:
        statement = statement.where(price >= min_price)
    if max_price is not None:
        statement = statement.where(price <= max_price)
    if min_level is not None:
        statement = statement.where(SearchDocument.best_seller_level >= min_level)
        if of_others:
            statement = statement.where(_has(db, Seller.verification_level >= min_level))
    if min_rating is not None:
        # The product's average rating from its published reviews (D.8's
        # rating filter; D-080): rating_sum / review_count >= min_rating,
        # written without division. A product nobody has rated is left out.
        statement = statement.where(
            select(RatingSummary.subject_id)
            .where(
                RatingSummary.subject_type == "product",
                RatingSummary.subject_id == SearchDocument.product_id,
                RatingSummary.review_count > 0,
                RatingSummary.rating_sum >= min_rating * RatingSummary.review_count,
            )
            .exists()
        )
    if in_stock_only:
        statement = statement.where(in_stock)

    if asked is not None:
        _use_word_index(db)
    counted = statement.add_columns(fits.label("fits")).subquery()
    total, fitting = db.execute(
        select(func.count(), func.count().filter(counted.c.fits > 0)).select_from(counted)
    ).one()
    if not fitting:
        less = asked.with_less() if asked is not None else None
        if less is not None and asked is not None and _somewhere(db, asked):
            less = None  # only what was chosen beside the words hides them
        if less is not None:
            # No goods have all of it: the ones that were asked for all the same.
            return search(
                db, query, language=language, category=category, brand=brand,
                condition=condition, min_price=min_price, max_price=max_price,
                min_level=min_level, min_rating=min_rating, in_stock_only=in_stock_only,
                zone=zone, max_delivery_hours=max_delivery_hours, sort=sort, limit=limit,
                offset=offset, user_id=user_id, log=log, names_only=names_only, asked=less,
                store=store,
            )  # fmt: skip
        # Only goods of another kind hold these words: they are near, and no answer (D-169).
        total = 0

    # What was asked for, and can be ordered now, stands before what cannot: its shop is away, or it
    # is sold out (D-171, D-173). Both before what only sounds alike, and neither before goods that
    # have more of what was typed: "for women", or the 13 of an iPhone.
    meant = or_(fits == 2, how_well > matching.ALIKE)
    now_first = case((and_(meant, in_stock), 2), (meant, 1), else_=0)
    fresh = SearchDocument.freshest_price_at >= _sink_before(db)
    # Without words, the order of the home page's "Popular" (P-123-2).
    relevance = (
        *(
            (
                fits.desc(),
                around.desc(),
                # Of what was meant, what comes to the buyer's place first (D-180); what only sounds
                # alike stands behind it, wherever it goes.
                *((case((meant, 1), else_=0).desc(), *near_first) if near_first else ()),
                now_first.desc(),
                how_well.desc(),
                exactly.desc(),
                in_stock.desc(),
            )
            if normalized
            else (
                *near_first,
                in_stock.desc(),
                SearchDocument.popularity.desc(),
                SearchDocument.seller_count.desc(),
            )
        ),
        fresh.desc().nulls_last(),
        SearchDocument.best_seller_level.desc(),
        price.asc().nulls_last(),
        SearchDocument.popularity.desc(),
        SearchDocument.product_id,
    )
    # Whatever the order: goods of another kind stand behind those that were asked for.
    # Whatever comes to the buyer's place stands before what does not (D-180).
    first = (*((case((fits > 0, 1), else_=0).desc(),) if normalized else ()), *near_first)
    if sort == "price":
        order: tuple[Any, ...] = (
            *first,
            in_stock.desc(),
            price.asc().nulls_last(),
            *relevance,
        )
    elif sort == "freshness":
        order = (
            *first,
            in_stock.desc(),
            SearchDocument.freshest_price_at.desc().nulls_last(),
            *relevance,
        )
    elif sort == "total":
        # Total cost to the door (C-03): never changed by a paid placement.
        order = (*first, delivered.c.total.asc().nulls_last(), *relevance)
    elif sort == "newest":
        # The product that a shop first offered last (PROVISIONAL P-123-5).
        first_offered = _first_offered(shop)
        statement = statement.join(
            first_offered, first_offered.c.product_id == SearchDocument.product_id, isouter=True
        )
        order = (*first, in_stock.desc(), first_offered.c.at.desc().nulls_last(), *relevance)
    else:
        order = relevance
    found = (
        db.execute(
            statement.add_columns(lowest.label("lowest"), in_stock.label("can_be_ordered"))
            .order_by(*order, SearchDocument.product_id)
            .limit(limit)
            .offset(offset)
        ).all()
        if total
        else []
    )
    docs: list[SearchDocument] = [row[0] for row in found]
    prices = (
        {row[0].product_id: (row.lowest, row.can_be_ordered) for row in found}
        if wanted or of_others
        else None
    )
    totals: dict[uuid.UUID, dict[str, Any]] = {}
    if delivered is not None and docs:
        totals = {
            row.product_id: {
                "product_id": row.product_id,
                "total_santim": int(row.total),
                "fastest_hours": int(row.hours),
            }
            for row in db.execute(
                select(delivered).where(
                    delivered.c.product_id.in_([doc.product_id for doc in docs])
                )
            )
        }

    did_you_mean: list[dict[str, Any]] = []
    near: list[dict[str, Any]] = []
    elsewhere = False
    if total == 0 and normalized and not names_only and shop is None:
        did_you_mean = _cards(db, _alike(db, normalized), language)
        near = _cards(
            db, _near(db, asked, [card["product_id"] for card in did_you_mean], place), language
        )

    if total == 0 and not normalized and path is not None and not names_only and shop is None:
        docs_near, elsewhere = _in_the_neighbourhood(db, path, place)
        near = _cards(db, docs_near, language)

    # Nor is it missing where only what this person has hidden has it (D-216).
    if log and raw and offset == 0 and shop is None and (total or not of_others):
        db.add(
            SearchQuery(
                query=raw,
                normalized=normalized,
                script=detect_script(raw),
                # What is asked for with a word that no goods have was not found (D-169).
                result_count=0 if asked is not None and asked.without else total,
                user_id=user_id,
            )
        )
        db.flush()
    results = _names(db, docs, language) if names_only else _cards(db, docs, language, prices)
    # What was chosen speaks of the results; "did you mean" is about words only.
    facts = [] if names_only else card_facts(
        db, results, condition=condition, min_level=min_level, place=place,
        max_hours=max_delivery_hours, shop=shop,
    ) or card_facts(db, [*did_you_mean, *near], place=place)  # fmt: skip
    return {
        "query": raw,
        "total": total,
        "zone_code": zone if place is not None else None,
        "zone_name_am": place.zone.name_am if place is not None else None,
        "zone_name_en": place.zone.name_en if place is not None else None,
        "store_name": store_name,
        "delivered": [totals[doc.product_id] for doc in docs if doc.product_id in totals],
        "results": results,
        "did_you_mean": did_you_mean,
        "near": near,
        "near_is_elsewhere": elsewhere,
        "without": asked.without if asked is not None and total else [],
        "on_cards": facts,
    }


def _somewhere(db: Session, asked: matching.Plan) -> bool:
    """Whether goods that fit are here at all, whatever filters were chosen."""
    fitting = _public_documents(db).where(asked.is_there(), asked.fits() > 0)
    return db.scalar(select(fitting.exists())) is True


def _alike(db: Session, normalized: str) -> list[SearchDocument]:
    """Nothing has every word: what has some of them by its letters, the closest first."""
    _use_letter_threshold(db)
    words = normalized.split(" ")
    closeness = sum((_closeness(word) for word in words[1:]), _closeness(words[0]))
    return list(
        db.scalars(
            _public_documents(db)
            .where(or_(*(_close_enough(word) for word in words)))
            .order_by(closeness.desc(), SearchDocument.product_id)
            .limit(3)
        )
    )


def _in_the_neighbourhood(
    db: Session, path: str, place: Place | None
) -> tuple[list[SearchDocument], bool]:
    """For a category without goods (D-169): what can be ordered in the nearest one above it
    that has some, and else anywhere (then True)."""
    parts = path.split("/")
    for count in range(len(parts) - 1, -1, -1):
        statement = _public_documents(db).where(SearchDocument.in_stock)
        if count:
            statement = statement.where(
                SearchDocument.category_path.startswith("/".join(parts[:count]) + "/")
            )
        if place is not None:
            statement, near = _nearest_first(db, statement, place)
            statement = statement.order_by(near.desc())
        found = list(
            db.scalars(
                statement.order_by(
                    SearchDocument.popularity.desc(),
                    SearchDocument.seller_count.desc(),
                    SearchDocument.product_id,
                ).limit(NEAR_SHOWN)
            )
        )
        if found:
            return found, not count
    return [], False


def _near(
    db: Session, asked: matching.Plan | None, but: list[uuid.UUID], place: Place | None
) -> list[SearchDocument]:
    """Goods that are near what nobody sells (D-169), of those that can be ordered now."""
    how_near = asked.near(db) if asked is not None else None
    if how_near is None:
        return []
    statement = _public_documents(db).where(
        how_near > 0, SearchDocument.in_stock, SearchDocument.product_id.not_in(but)
    )
    order: tuple[Any, ...] = (how_near.desc(),)
    if place is not None:
        statement, comes = _nearest_first(db, statement, place)
        order = (how_near.desc(), comes.desc())
    return list(
        db.scalars(
            statement.order_by(
                *order, SearchDocument.popularity.desc(),
                SearchDocument.seller_count.desc(), SearchDocument.product_id,
            )
            .limit(NEAR_SHOWN)
        )
    )  # fmt: skip


def suggest(db: Session, query: str, *, language: str, limit: int = 8) -> list[dict[str, Any]]:
    """Names as the buyer types: the same matching, nothing logged."""
    if not normalize_text(query.strip()[:MAX_QUERY_LENGTH]):
        return []
    found = search(db, query, language=language, limit=limit, log=False, names_only=True)
    return [
        {"slug": c["slug"], "name": c["name"], "lang": other_language(c["name"], language)}
        for c in found["results"]
    ]


def zero_result_queries(db: Session, *, since: Any, limit: int) -> list[dict[str, Any]]:
    """What buyers searched for and did not find, most frequent first (AD-07)."""
    rows = db.execute(
        select(
            SearchQuery.normalized,
            func.count().label("searches"),
            func.max(SearchQuery.created_at).label("last_searched_at"),
            func.min(SearchQuery.query).label("example"),
        )
        .where(SearchQuery.result_count == 0, SearchQuery.created_at >= since)
        .group_by(SearchQuery.normalized)
        .order_by(func.count().desc(), SearchQuery.normalized)
        .limit(limit)
    ).all()
    return [dict(row._mapping) for row in rows]
