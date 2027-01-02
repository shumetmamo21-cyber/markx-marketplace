"""Read queries for offers. Nothing here changes data.

The ranking of offers on a product page is computed on every read and never
stored (blueprint D.7, G.4).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Sequence
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from markx.audit.models import AuditLog
from markx.catalog import choices, visibility
from markx.catalog.models import (
    Category,
    CategoryTranslation,
    ImageKind,
    ImageStatus,
    Product,
    ProductImage,
    ProductTranslation,
    ProductVariant,
)
from markx.catalog.selectors import resolve_merged, variant_labels
from markx.core import settings_store, shell
from markx.core.errors import NotFound
from markx.delivery import places, ways
from markx.delivery.ways import Place, Sends, Way
from markx.images import selectors as image_selectors
from markx.images.selectors import first_thumbnails, taken_down_thumbnails
from markx.offers import digital, family, shelf, sizes
from markx.offers.models import (
    Condition,
    Inventory,
    InventoryMovement,
    Offer,
    OfferPriceHistory,
    OfferStatus,
)
from markx.reviews.selectors import card_ratings, shop_ratings
from markx.saying_no import hidden
from markx.sellers import opening
from markx.sellers.models import Seller, SellerStatus, Store
from markx.sellers.opening import Opening
from markx.trust.models import Report, ReportStatus, ReportTarget

# Buyers see whether an offer is in stock, not a competitor-readable count.
PUBLIC_STOCK_CAP = 5


def _product_names(db: Session, product_ids: set[uuid.UUID], language: str) -> dict[uuid.UUID, str]:
    names: dict[uuid.UUID, dict[str, str]] = {}
    if product_ids:
        for t in db.scalars(
            select(ProductTranslation).where(ProductTranslation.product_id.in_(product_ids))
        ):
            names.setdefault(t.product_id, {})[t.language] = t.name
    other = "en" if language == "am" else "am"
    return {pid: by.get(language) or by.get(other) or "" for pid, by in names.items()}


def _choice_lines(
    product: Product, each: list[family.Choice], aways: dict[uuid.UUID, shelf.Away], language: str
) -> list[dict[str, Any]]:
    """Each size or colour as its shop sees it (D-209)."""
    out = []
    for one in each:
        away = aways.get(one.offer.id, shelf.NOTHING)
        out.append(
            {
                "offer_id": one.offer.id,
                "words": [
                    choices.word_of(way, word, language)
                    for way, word in zip(
                        choices.read(product.choices), one.variant.choice or [], strict=False
                    )
                ],
                "kept": one.variant.choice or [],
                "label": choices.label(product.choices, one.variant.choice or [], language),
                "price_santim": one.offer.price_santim,
                "own_price": one.offer.own_price,
                "on_hand": one.inventory.on_hand - away.pieces,
                "reserved": one.inventory.reserved - away.pieces,
                "available": one.inventory.on_hand - one.inventory.reserved,
                "on_the_way": away.on_the_way,
            }
        )
    return out


def _seller_row(
    offer: Offer, inventory: Inventory, variant: ProductVariant, product: Product, name: str,
    sink_before: datetime, label: str, thumb: str | None, aways: dict[uuid.UUID, shelf.Away],
    several: list[family.Choice], language: str,
) -> dict[str, Any]:  # fmt: skip
    """One product of the shop. In several sizes (D-209) the counts are those of all together, the
    price is the one that holds for all, and each size stands in `choices`."""
    each = several or [family.Choice(offer, inventory, variant)]
    lines = _choice_lines(product, each, aways, language)
    price = next((one.offer for one in each if not one.offer.own_price), each[0].offer)
    statuses = {one.offer.status for one in each}
    status = next(one.value for one in OfferStatus if one in statuses)
    available = sum(one["available"] for one in lines)
    # Made to order (D-114) and digital (D-115): no stock count.
    unstocked = offer.unstocked
    return {
        "id": offer.id,
        "variant_id": offer.variant_id,
        "product_id": product.id,
        "product_slug": product.slug,
        "product_name": name,
        "thumb_url": thumb,
        "variant_attributes": variant.attribute_values,
        "variant_label": label,
        "model_code": variant.model_code,
        "condition": offer.condition,
        "price_santim": price.price_santim,
        "unit": product.unit,
        "most_per_order": offer.most_per_order,
        "currency": offer.currency,
        "warranty_months": offer.warranty_months,
        "warranty_note": offer.warranty_note,
        "delivers_by_seller_rider": offer.delivers_by_seller_rider,
        "delivers_by_partner_courier": offer.delivers_by_partner_courier,
        "offers_shop_collection": offer.offers_shop_collection,
        "own_town_only": offer.own_town_only,
        "status": status,
        # What is in the shop now, and what of it is kept for orders (D-185).
        "on_hand": sum(one["on_hand"] for one in lines),
        "reserved": sum(one["reserved"] for one in lines),
        "available": available,
        "on_the_way": sum(one["on_the_way"] for one in lines),
        "choices": lines if several else [],
        "low_stock_threshold": inventory.low_stock_threshold,
        # Made to order keeps no stock, so it is never "low" (D-114), nor is
        # a digital item (D-115).
        "is_low_stock": not unstocked and available <= inventory.low_stock_threshold,
        "made_to_order_days": offer.made_to_order_days,
        "digital_delivery": offer.digital_delivery,
        # A shop's own listing (D-114) is changed on its listing page.
        "is_own_listing": product.owner_seller_id is not None,
        "needs_confirmation": any(
            one.offer.status == OfferStatus.STALE
            or (
                one.offer.status == OfferStatus.ACTIVE
                and one.offer.price_confirmed_at < sink_before
            )
            for one in each
        ),
        "price_confirmed_at": min(one.offer.price_confirmed_at for one in each),
        "stock_confirmed_at": offer.stock_confirmed_at,
        "created_at": offer.created_at,
    }


def _seller_query(seller_id: uuid.UUID) -> Any:
    return (
        select(Offer, Inventory, ProductVariant, Product)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(Offer.seller_id == seller_id)
    )


def names_of(
    db: Session, seller_id: uuid.UUID, offer_ids: list[uuid.UUID], language: str
) -> list[dict[str, Any]]:
    """These products of the shop by name, in the order of the list."""
    rows = {
        offer.id: (offer, variant, product)
        for offer, _, variant, product in db.execute(
            _seller_query(seller_id).where(Offer.id.in_(offer_ids))
        )
    }
    products = [product for _, _, product in rows.values()]
    names = _product_names(db, {product.id for product in products}, language)
    labels = variant_labels(db, products, language)
    thumbs = first_thumbnails(db, sorted({product.id for product in products}))
    return [
        {
            "offer_id": offer.id,
            "name": names.get(product.id, ""),
            # All its sizes are meant (D-209).
            "variant_label": "" if product.choices else labels.get(variant.id, ""),
            "thumb_url": thumbs.get(product.id),
        }
        for offer, variant, product in (rows[one] for one in offer_ids if one in rows)
    ]


def _sink_before(db: Session) -> datetime:
    return datetime.now(UTC) - timedelta(days=settings_store.get_int(db, "offers.sink_after_days"))


def how_many_offers(db: Session, seller_ids: Sequence[uuid.UUID]) -> int:
    """How many products these shops have, without those that they took off."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(Offer)
            .join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(
                Offer.seller_id.in_(seller_ids),
                Offer.status != OfferStatus.REMOVED,
                family.stands_for_all(),
            )
        )
        or 0
    )


def seller_offers(
    db: Session,
    seller_id: uuid.UUID,
    language: str,
    *,
    status: str | None,
    after: uuid.UUID | None,
    before: uuid.UUID | None = None,
    newest_first: bool = False,
    limit: int,
) -> list[dict[str, Any]]:
    """The seller's quick-edit list, oldest first or newest first, paged by
    cursor. Removed offers are listed only when asked for. A product in several sizes is one line."""
    query = (
        _seller_query(seller_id)
        .where(family.stands_for_all())
        .order_by(Offer.id.desc() if newest_first else Offer.id)
        .limit(limit)
    )
    if status is not None:
        query = query.where(Offer.status == status)
    else:
        query = query.where(Offer.status != OfferStatus.REMOVED)
    if after is not None:
        query = query.where(Offer.id > after)
    if before is not None:
        query = query.where(Offer.id < before)
    rows = db.execute(query).all()
    names = _product_names(db, {product.id for _, _, _, product in rows}, language)
    labels = variant_labels(db, (product for *_, product in rows), language)
    thumbs = first_thumbnails(db, sorted({product.id for *_, product in rows}))
    sink_before = _sink_before(db)
    several = family.of_products(db, [product for *_, product in rows])
    away = shelf.away(
        db,
        [offer.id for offer, *_ in rows]
        + [one.offer.id for each in several.values() for one in each],
    )
    return [
        _seller_row(
            offer, inventory, variant, product, names.get(product.id, ""), sink_before,
            "" if several.get(product.id) else labels.get(variant.id, ""),
            thumbs.get(product.id), away, several.get(product.id, []), language,
        )
        for offer, inventory, variant, product in rows
    ]  # fmt: skip


def seller_offer_detail(
    db: Session, seller_id: uuid.UUID, offer_id: uuid.UUID, language: str
) -> dict[str, Any]:
    row = db.execute(_seller_query(seller_id).where(Offer.id == offer_id)).first()
    if row is None:
        raise NotFound("offer_not_found", "That offer was not found.")
    offer, inventory, variant, product = row
    names = _product_names(db, {product.id}, language)
    several = family.of_products(db, [product]).get(product.id, [])
    out = _seller_row(
        offer, inventory, variant, product, names.get(product.id, ""), _sink_before(db),
        "" if several else variant_labels(db, [product], language).get(variant.id, ""),
        first_thumbnails(db, [product.id]).get(product.id),
        shelf.away(db, [offer.id, *(one.offer.id for one in several)]), several, language,
    )  # fmt: skip
    out["price_history"] = [
        {
            "old_price_santim": h.old_price_santim,
            "new_price_santim": h.new_price_santim,
            "changed_at": h.changed_at,
        }
        for h in db.scalars(
            select(OfferPriceHistory)
            .where(OfferPriceHistory.offer_id == offer.id)
            .order_by(OfferPriceHistory.changed_at.desc(), OfferPriceHistory.id.desc())
            .limit(50)
        )
    ]
    out["movements"] = [
        {
            "delta_on_hand": m.delta_on_hand,
            "delta_reserved": m.delta_reserved,
            "on_hand_after": m.on_hand_after,
            "reserved_after": m.reserved_after,
            "reason": m.reason,
            "created_at": m.created_at,
        }
        for m in db.scalars(
            select(InventoryMovement)
            .where(InventoryMovement.offer_id == offer.id)
            .order_by(InventoryMovement.created_at.desc(), InventoryMovement.id.desc())
            .limit(50)
        )
    ]
    return out


def seller_dashboard(db: Session, seller_id: uuid.UUID) -> dict[str, int]:
    """Counts for the dashboard shell (blueprint D.4): what needs attention."""

    def lines(*columns: Any) -> Any:
        """A product in several sizes counts once (D-209)."""
        return (
            select(*columns, func.count(family.LINE.distinct()))
            .select_from(Offer)
            .join(ProductVariant, ProductVariant.id == Offer.variant_id)
            .join(Product, Product.id == ProductVariant.product_id)
            .where(Offer.seller_id == seller_id)
        )

    by_status = dict(db.execute(lines(Offer.status).group_by(Offer.status)).all())
    # Few are left: of a product in several sizes, of all of them together.
    free = (
        select(family.LINE)
        .select_from(Offer)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .where(
            Offer.seller_id == seller_id,
            Offer.status == OfferStatus.ACTIVE,
            Offer.made_to_order_days.is_(None),
            Offer.digital_delivery.is_(None),
        )
        .group_by(family.LINE)
        .having(
            func.sum(Inventory.on_hand - Inventory.reserved)
            <= func.min(Inventory.low_stock_threshold)
        )
        .subquery()
    )
    low_stock = db.scalar(select(func.count()).select_from(free))
    unconfirmed = db.scalar(
        lines().where(
            Offer.status == OfferStatus.ACTIVE, Offer.price_confirmed_at < _sink_before(db)
        )
    )
    return {
        "active_offers": int(by_status.get(OfferStatus.ACTIVE, 0)),
        "paused_offers": int(by_status.get(OfferStatus.PAUSED, 0)),
        "stale_offers": int(by_status.get(OfferStatus.STALE, 0)),
        "low_stock_offers": int(low_stock or 0),
        "prices_to_confirm": int(unconfirmed or 0) + int(by_status.get(OfferStatus.STALE, 0)),
    }


# -- public ----------------------------------------------------------------------


def _live_offers(db: Session) -> Any:
    """Offers a buyer may see: active, from a trading seller verified to the
    level the launch policy requires (blueprint D.1, D.3), whose new orders
    are not paused for an unpaid bill (D-116, PROVISIONAL P-116-5)."""
    return (
        select(Offer, Inventory, Seller, Store)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .join(Seller, Seller.id == Offer.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .where(
            Offer.status == OfferStatus.ACTIVE,
            Seller.status == SellerStatus.ACTIVE,
            Seller.bill_paused_at.is_(None),
            shell.only_sold_here(Offer.digital_delivery.is_not(None)),
            hidden.not_hidden(db, Seller.id),
        )
    )


def _public_row(
    offer: Offer,
    inventory: Inventory,
    seller: Seller,
    store: Store,
    hours: Opening | None,
    town: dict[str, Any],
    sends: Sends,
    unit: str,
) -> dict[str, Any]:
    available = max(inventory.on_hand - inventory.reserved, 0)
    # Made to order (D-114): nothing is on the shelf, and it can always be
    # ordered; the shop makes it in `made_to_order_days` days. A digital item
    # (D-115) has no shelf either: it is released when the shop records the
    # payment.
    unstocked = offer.unstocked
    return {
        "id": offer.id,
        "variant_id": offer.variant_id,
        "condition": offer.condition,
        "price_santim": offer.price_santim,
        "unit": unit,
        "most_per_order": offer.most_per_order,
        "currency": offer.currency,
        "warranty_months": offer.warranty_months,
        "warranty_note": offer.warranty_note,
        "in_stock": unstocked or available > 0,
        "available": PUBLIC_STOCK_CAP if unstocked else min(available, PUBLIC_STOCK_CAP),
        "made_to_order_days": offer.made_to_order_days,
        "digital_delivery": offer.digital_delivery,
        "store_slug": store.slug,
        "store_name": store.name,
        "seller_verification_level": seller.verification_level,
        **{key: town[key] for key in ("town_code", "town_name_am", "town_name_en")},
        "brought_in_own_town": sends.brought(offer),
        "sent_to_other_towns": sends.other_towns != "none"
        and ways.is_sent(offer)
        and not offer.own_town_only,
        "offers_shop_collection": sends.collected(offer),
        "price_confirmed_at": offer.price_confirmed_at,
        # When it answers, and whether it takes orders at all now (D-171).
        "opening": hours,
        "takes_orders": hours is None or hours.takes_orders,
    }


def product_offers(
    db: Session, slug: str, *, zone_code: str | None, variant_id: uuid.UUID | None
) -> dict[str, Any]:
    """Every live offer for a product, ranked (blueprint D.7, C-04).

    Order: what can be ordered now before what is out of stock or whose shop is away (D-171);
    a recently confirmed price before one
    that has sunk; then the lowest total cost (price plus the cheapest delivery
    to the buyer's place, `delivery.ways`); then the higher seller level; then the
    most recently confirmed price. When the place is known, what comes there stands
    before what can be fetched in the same town, and that before what cannot be had
    there, whatever the age of its price (D-180). Seller performance figures join this order
    once orders exist to measure.
    """
    not_found = NotFound("product_not_found", "That product was not found.")
    product = db.scalar(select(Product).where(Product.slug == slug))
    if product is None:
        raise not_found
    product = resolve_merged(db, product)
    if not visibility.is_shown(db, product):  # approved, with a ready photo (D-113)
        raise not_found

    place = ways.place_of(db, zone_code) if zone_code is not None else None

    min_level = settings_store.get_int(db, "sellers.min_level_to_publish")
    query = (
        _live_offers(db)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(
            ProductVariant.product_id == product.id,
            ProductVariant.is_active,
            Seller.verification_level >= min_level,
        )
    )
    if variant_id is not None:
        query = query.where(Offer.variant_id == variant_id)
    sink_before = _sink_before(db)
    rows = db.execute(query).all()
    sellers = {seller.id for _, _, seller, _ in rows}
    openings = opening.openings(db, sellers)
    stars = shop_ratings(db, sorted(sellers))
    towns, sends = places.of_shops(db, sorted(sellers)), ways.sends(db, sellers)
    there = ways.of_shops(db, place, sellers) if place is not None else {}

    ranked: list[tuple[tuple[Any, ...], dict[str, Any]]] = []
    for offer, inventory, seller, store in rows:
        row = _public_row(
            offer, inventory, seller, store, openings[seller.id], towns[seller.id],
            sends[seller.id], product.unit,
        )  # fmt: skip
        can_be_ordered = row["in_stock"] and row["takes_orders"]
        row.update(_to_the_place(there, place, offer, seller))
        row["total_santim"] = offer.price_santim + (row["delivery_fee_santim"] or 0)
        sunk = offer.price_confirmed_at < sink_before
        row["price_is_fresh"] = not sunk
        row["store_rating_average"], row["store_rating_count"] = stars.get(seller.id, (None, 0))
        key = (
            not can_be_ordered,
            not row["in_stock"],
            _how_near(place, row),
            sunk,
            row["total_santim"],
            -seller.verification_level,
            -offer.price_confirmed_at.timestamp(),
            str(offer.id),
        )
        ranked.append((key, row))
    ranked.sort(key=lambda pair: pair[0])
    offers = [row for _, row in ranked]
    # The best offer of each version, and why: every version is bought by itself.
    versions: set[uuid.UUID] = set()
    for row in offers:
        row["is_default"] = (
            row["in_stock"] and row["takes_orders"] and row["variant_id"] not in versions
        )
        row["default_reason"] = None
        if row["is_default"]:
            row["default_reason"] = (
                "lowest_total_delivered" if row["delivery_fee_santim"] is not None
                else "lowest_price"
            )  # fmt: skip
        versions.add(row["variant_id"])
    in_stock_prices = [
        row["price_santim"] for row in offers if row["in_stock"] and row["takes_orders"]
    ] or [row["price_santim"] for row in offers if row["in_stock"]]
    return {
        "product_slug": product.slug,
        "zone_code": place.zone.code if place else None,
        "zone_name_am": place.zone.name_am if place else None,
        "zone_name_en": place.zone.name_en if place else None,
        # Several sizes of a shop's own product are one offer (D-209).
        "offer_count": len(offers) if product.choices is None else min(len(offers), 1),
        "lowest_price_santim": min(in_stock_prices) if in_stock_prices else None,
        "offers": offers,
        "only_on_the_site": not shell.sells_digital()
        and bool(
            db.scalar(
                select(Offer.id)
                .join(ProductVariant, ProductVariant.id == Offer.variant_id)
                .where(ProductVariant.product_id == product.id, Offer.digital_delivery.is_not(None))
                .limit(1)
            )
        ),
    }


def next_best_offer(
    db: Session,
    variant_id: uuid.UUID,
    *,
    zone_code: str | None,
    exclude_seller_id: uuid.UUID,
    refusing: Collection[uuid.UUID] = (),
) -> dict[str, Any] | None:
    """The best offer in stock for the same variant from another seller, by
    the product page's own ranking (blueprint C-26), or None when there is
    none that can be had at the buyer's place (D-180). Used when a seller declines an order or lets it expire.
    `refusing`: shops that take nothing from this buyer (D-216)."""
    row = db.execute(
        select(Product.slug)
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .where(ProductVariant.id == variant_id)
    ).first()
    excluded = set(
        db.scalars(select(Store.slug).where(Store.seller_id.in_({exclude_seller_id, *refusing})))
    )
    if row is None:
        return None
    try:
        ranked = product_offers(db, row.slug, zone_code=zone_code, variant_id=variant_id)
    except NotFound:
        # The product was withdrawn, or the buyer's zone closed: nothing to suggest.
        return None
    place = ways.place_of(db, zone_code) if zone_code is not None else None
    for offer in ranked["offers"]:
        if (
            offer["in_stock"]
            and offer["takes_orders"]
            and offer["store_slug"] not in excluded
            and _how_near(place, offer) < 2
        ):
            return dict(offer, product_slug=ranked["product_slug"])
    return None


def _to_the_place(
    there: dict[uuid.UUID, list[Way]], place: Place | None, offer: Offer, seller: Seller
) -> dict[str, Any]:
    """The cheapest way of an offer to the buyer's place, and whether its shop is there."""
    # The cheapest stands first.
    way = next((one for one in there.get(seller.id, []) if one.carries(offer)), None)
    return {
        "delivery_fee_santim": way.fee_santim if way else None,
        "delivery_method": way.method.value if way else None,
        "delivery_promised_hours": way.hours if way else None,
        "in_the_same_town": place is not None
        and place.town.id == seller.town_id
        and not place.town.is_other,
    }


def _how_near(place: Place | None, row: dict[str, Any]) -> int:
    """0: it comes to the buyer's place, or nobody has said where that is. 1: it can be fetched in
    the same town. 2: it cannot be had there, and the page says so (D-180)."""
    if place is None or row["digital_delivery"] or row["delivery_fee_santim"] is not None:
        return 0
    return 1 if row["in_the_same_town"] and row["offers_shop_collection"] else 2


def _of_several(product: Product, each: list[family.Choice], language: str) -> dict[str, Any]:
    """What one line says of a product in several sizes (D-209): the lowest price of what is there,
    whether the others cost more, and which sizes there are."""
    if not each:
        return {"prices_differ": False, "comes_in": ""}
    there = [one for one in each if one.offer.unstocked or one.available > 0]
    prices = [one.offer.price_santim for one in there or each]
    unstocked = each[0].offer.unstocked
    return {
        "price_santim": min(prices),
        "prices_differ": min(prices) < max(prices),
        "in_stock": bool(there),
        "available": PUBLIC_STOCK_CAP
        if unstocked
        else min(sum(one.available for one in each), PUBLIC_STOCK_CAP),
        "comes_in": choices.comes_in(
            product.choices, [one.variant.choice or [] for one in there or each], language
        ),
    }


def store_price_list(
    db: Session, store_slug: str, language: str, *, limit: int | None, zone_code: str | None = None
) -> list[dict[str, Any]]:
    """A store's live offers with product names: what stands on the shop's page, and what its price
    list for its channel is made from (S-10, `offers/price_list.py`; no `limit`). With a place, the
    price and the days of the delivery there, and what comes there first (D-180)."""
    place = ways.place_of(db, zone_code) if zone_code is not None else None
    min_level = settings_store.get_int(db, "sellers.min_level_to_publish")
    rows = db.execute(
        _live_offers(db)
        .add_columns(ProductVariant, Product)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            Store.slug == store_slug,
            Seller.verification_level >= min_level,
            visibility.shown_to_buyers(),  # approved, with a ready photo (D-113)
            ProductVariant.is_active,
            family.stands_for_all(),  # several sizes are one product (D-209)
        )
        .order_by(Offer.id)
        .limit(limit)
    ).all()
    product_ids = {product.id for *_, product in rows}
    names = _product_names(db, product_ids, language)
    labels = variant_labels(db, (product for *_, product in rows), language)
    thumbs = first_thumbnails(db, sorted(product_ids))
    ratings = card_ratings(db, sorted(product_ids))
    sink_before = _sink_before(db)
    sellers = {seller.id for _, _, seller, *_ in rows}
    openings = opening.openings(db, sellers)
    towns, sends = places.of_shops(db, sorted(sellers)), ways.sends(db, sellers)
    there = ways.of_shops(db, place, sellers) if place is not None else {}
    several = family.of_products(db, [product for *_, product in rows])
    out = []
    for offer, inventory, seller, store, variant, product in rows:
        row = _public_row(
            offer, inventory, seller, store, openings[seller.id], towns[seller.id],
            sends[seller.id], product.unit,
        )  # fmt: skip
        row.update(_of_several(product, several.get(product.id, []), language))
        row.update(_to_the_place(there, place, offer, seller))
        row["product_slug"] = product.slug
        row["product_name"] = names.get(product.id, "")
        row["thumb_url"] = thumbs.get(product.id)
        row["variant_attributes"] = variant.attribute_values
        row["variant_label"] = "" if product.choices else labels.get(variant.id, "")
        row["price_is_fresh"] = offer.price_confirmed_at >= sink_before
        row["rating_average"], row["rating_count"] = ratings.get(product.id, (None, 0))
        out.append(row)
    return sorted(out, key=lambda row: _how_near(place, row))


def held_offers(
    db: Session, language: str, *, before: uuid.UUID | None, limit: int
) -> list[dict[str, Any]]:
    """Offers under a staff takedown (D-032), newest takedown first, with the
    reason staff gave, for the moderation queue where a hold is lifted."""
    query = (
        select(Offer, ProductVariant, Product, Store)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(Store, Store.seller_id == Offer.seller_id)
        # Several sizes were taken down together, and come back together (D-209).
        .where(Offer.removed_by_staff_at.is_not(None), family.stands_for_all())
        .order_by(Offer.removed_by_staff_at.desc(), Offer.id.desc())
        .limit(limit)
    )
    if before is not None:
        held_at = db.scalar(select(Offer.removed_by_staff_at).where(Offer.id == before))
        if held_at is None:
            # A cursor that is not a held offer (lifted since, or never one)
            # ends the list rather than starting it again.
            return []
        query = query.where(
            (Offer.removed_by_staff_at < held_at)
            | ((Offer.removed_by_staff_at == held_at) & (Offer.id < before))
        )
    rows = db.execute(query).all()
    products = {product.id: product for _, _, product, _ in rows}
    names = _product_names(db, set(products), language)
    labels = variant_labels(db, products.values(), language)
    reasons: dict[str, str] = {}
    if rows:
        for target_id, after in db.execute(
            select(AuditLog.target_id, AuditLog.after)
            .where(
                AuditLog.action == "offer.staff_remove",
                AuditLog.target_type == "offer",
                AuditLog.target_id.in_([str(offer.id) for offer, *_ in rows]),
            )
            .order_by(AuditLog.id)
        ).all():
            # The latest takedown's reason wins.
            if isinstance(after, dict) and isinstance(after.get("reason"), str):
                reasons[target_id] = after["reason"]
    return [
        {
            "id": offer.id,
            "seller_id": offer.seller_id,
            "store_slug": store.slug,
            "store_name": store.name,
            "product_slug": product.slug,
            "product_name": names.get(product.id, ""),
            "variant_label": labels.get(variant.id, ""),
            "condition": offer.condition,
            "price_santim": offer.price_santim,
            "unit": product.unit,
            "status": offer.status,
            "removed_by_staff_at": offer.removed_by_staff_at,
            "reason": reasons.get(str(offer.id)),
        }
        for offer, variant, product, store in rows
    ]


# -- the price-history chart (blueprint C-21, D.7; D-106) ----------------------------------

# PROVISIONAL (P-106-2): the chart looks back this many days.
PRICE_HISTORY_DAYS = 90
_ADDIS = timezone(timedelta(hours=3), "EAT")  # Ethiopia keeps UTC+3 all year
_CONDITION_ORDER = [c.value for c in Condition]


def price_history(
    db: Session, slug: str, *, variant_id: uuid.UUID | None, now: datetime | None = None
) -> dict[str, Any]:
    """The lowest price of one version, day by day, for each condition
    (blueprint C-21), from the price changes already recorded (every offer's
    first price and each change since, `offer_price_history`).

    It is drawn from the offers a buyer can see today, the same ones the
    offers table lists: an offer counts from the day it was made, at the
    price it had at the end of each day (Addis Ababa time; today, now).
    Nothing is stored: like the best offer, the chart is read, never kept.
    Each series holds a step only where its lowest price changed."""
    not_found = NotFound("product_not_found", "That product was not found.")
    product = db.scalar(select(Product).where(Product.slug == slug))
    if product is None:
        raise not_found
    product = resolve_merged(db, product)
    if not visibility.is_shown(db, product):  # approved, with a ready photo (D-113)
        raise not_found
    variants = list(
        db.scalars(
            select(ProductVariant)
            .where(ProductVariant.product_id == product.id, ProductVariant.is_active)
            .order_by(ProductVariant.position, ProductVariant.id)
        )
    )
    chosen = next((v for v in variants if v.id == variant_id), None) if variant_id else None
    if variant_id is not None and chosen is None:
        raise NotFound("variant_not_found", "That version of the product was not found.")
    chosen = chosen or (variants[0] if variants else None)
    now = now or datetime.now(UTC)
    today = now.astimezone(_ADDIS).date()
    first_day = today - timedelta(days=PRICE_HISTORY_DAYS - 1)
    if product.unit_since is not None:
        # A price for a piece and one for a kilo are no two points of one line (D-215).
        first_day = max(first_day, product.unit_since.astimezone(_ADDIS).date())
    out: dict[str, Any] = {
        "product_slug": product.slug,
        "variant_id": chosen.id if chosen else None,
        "days": PRICE_HISTORY_DAYS,
        "unit": product.unit,
        "from_day": first_day,
        "to_day": today,
        "series": [],
    }
    if chosen is None:
        return out
    min_level = settings_store.get_int(db, "sellers.min_level_to_publish")
    offers: dict[uuid.UUID, Offer] = {
        offer.id: offer
        for offer, *_ in db.execute(
            _live_offers(db).where(
                Offer.variant_id == chosen.id, Seller.verification_level >= min_level
            )
        ).all()
    }
    changes: dict[uuid.UUID, list[tuple[datetime, int]]] = {key: [] for key in offers}
    if offers:
        for offer_id, changed_at, price in db.execute(
            select(
                OfferPriceHistory.offer_id,
                OfferPriceHistory.changed_at,
                OfferPriceHistory.new_price_santim,
            )
            .where(OfferPriceHistory.offer_id.in_(offers), OfferPriceHistory.changed_at <= now)
            .order_by(OfferPriceHistory.changed_at, OfferPriceHistory.id)
        ):
            changes[offer_id].append((changed_at, price))
    for key, history in changes.items():
        if not history:  # every offer records its first price; this guards an older row
            history.append((offers[key].created_at, offers[key].price_santim))
    for condition in _CONDITION_ORDER:
        mine = [changes[key] for key, offer in offers.items() if offer.condition == condition]
        if not mine:
            continue
        steps = _lowest_by_day(mine, first_day, today, now)
        if not steps:
            continue
        prices = [price for _, price in steps]
        out["series"].append({
            "condition": condition,
            "offers": len(mine),
            "current_santim": prices[-1],
            "lowest_santim": min(prices),
            "highest_santim": max(prices),
            "steps": [{"day": day, "price_santim": price} for day, price in steps],
        })  # fmt: skip
    return out


def _lowest_by_day(
    offers: list[list[tuple[datetime, int]]], first_day: date, today: date, now: datetime
) -> list[tuple[date, int]]:
    """The lowest end-of-day price of these offers, as the days where it changed."""
    steps: list[tuple[date, int]] = []
    seen = [0] * len(offers)  # per offer: how many of its changes are before the day's end
    day = first_day
    while day <= today:
        # The end of the day; for today, this moment (a change made now counts).
        end = (
            now + timedelta(microseconds=1)
            if day == today
            else datetime.combine(day + timedelta(days=1), time(), _ADDIS)
        )
        lowest: int | None = None
        for index, history in enumerate(offers):
            while seen[index] < len(history) and history[seen[index]][0] < end:
                seen[index] += 1
            if seen[index]:
                price = history[seen[index] - 1][1]
                lowest = price if lowest is None else min(lowest, price)
        if lowest is not None and (not steps or steps[-1][1] != lowest):
            steps.append((day, lowest))
        day += timedelta(days=1)
    return steps


# -- a shop's own listings (D-114) -----------------------------------------------


def _listing_query() -> Any:
    """Each listing with its one offer (the owner's) and that offer's stock; of one in several sizes
    (D-209) the offer that stands for all."""
    return (
        select(Product, Offer, Inventory)
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .join(
            Offer,
            and_(Offer.variant_id == ProductVariant.id, Offer.seller_id == Product.owner_seller_id),
        )
        .join(Inventory, Inventory.offer_id == Offer.id)
        .where(Product.owner_seller_id.is_not(None), family.stands_for_all())
    )


def _listing_rows(
    db: Session, rows: list[Any], language: str, viewer_user_id: uuid.UUID
) -> list[tuple[dict[str, Any], Product, Offer, Inventory]]:
    ids = sorted({product.id for product, _, _ in rows})
    names = _product_names(db, set(ids), language)
    thumbs = taken_down_thumbnails(db, ids, viewer_user_id) | first_thumbnails(db, ids)
    shown = visibility.shown_ids(db, set(ids))
    min_level = settings_store.get_int(db, "sellers.min_level_to_publish")
    sellers = {
        seller.id: seller
        for seller in db.scalars(
            select(Seller).where(Seller.id.in_({p.owner_seller_id for p, _, _ in rows}))
        )
    }
    several = family.of_products(db, [product for product, _, _ in rows])
    out = []
    for product, offer, inventory in rows:
        seller = sellers[product.owner_seller_id]
        unstocked = offer.unstocked
        each = several.get(product.id, [])
        available = (
            sum(one.available for one in each)
            if each
            else max(inventory.on_hand - inventory.reserved, 0)
        )
        prices = [one.offer.price_santim for one in each] or [offer.price_santim]
        price = next((one.offer for one in each if not one.offer.own_price), offer)
        row = {
            "product_id": product.id,
            "offer_id": offer.id,
            "slug": product.slug,
            "title": names.get(product.id, ""),
            "status": product.status,
            "offer_status": offer.status,
            "removed_by_staff": offer.removed_by_staff_at is not None,
            "price_santim": price.price_santim,
            "unit": product.unit,
            "price_from_santim": min(prices) if min(prices) < max(prices) else None,
            "choice_count": len(each),
            "available": PUBLIC_STOCK_CAP if unstocked else available,
            "made_to_order_days": offer.made_to_order_days,
            "digital_delivery": offer.digital_delivery,
            "handmade": product.handmade,
            "condition": offer.condition,
            "thumb_url": thumbs.get(product.id),
            "shown_to_buyers": product.id in shown
            and offer.status == OfferStatus.ACTIVE
            and seller.status == SellerStatus.ACTIVE
            and seller.bill_paused_at is None
            and seller.verification_level >= min_level
            and (unstocked or available > 0),
            "created_at": product.created_at,
        }
        out.append((row, product, offer, inventory))
    return out


def seller_listings(
    db: Session,
    seller_id: uuid.UUID,
    language: str,
    viewer_user_id: uuid.UUID,
    *,
    before: uuid.UUID | None,
    limit: int,
    key: str | None = None,
) -> list[dict[str, Any]]:
    """The shop's own listings, newest first, paged by cursor (D-114); with `key` the one
    that was made from that form, if it arrived (D-147)."""
    query = (
        _listing_query()
        .where(Product.owner_seller_id == seller_id)
        .order_by(Product.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(Product.id < before)
    if key is not None:
        query = query.where(Product.listing_key == key)
    rows = list(db.execute(query).all())
    return [row for row, *_ in _listing_rows(db, rows, language, viewer_user_id)]


def seller_listing_detail(
    db: Session,
    seller_id: uuid.UUID,
    product_id: uuid.UUID,
    language: str,
    viewer_user_id: uuid.UUID,
) -> dict[str, Any]:
    """One of the shop's own listings with everything its edit page needs.
    Another shop's listing, or a shared product, is not found."""
    found = db.execute(
        _listing_query().where(Product.owner_seller_id == seller_id, Product.id == product_id)
    ).all()
    if not found:
        raise NotFound("listing_not_found", "That listing was not found.")
    row, product, offer, inventory = _listing_rows(db, list(found), language, viewer_user_id)[0]
    texts = {
        t.language: t
        for t in db.scalars(
            select(ProductTranslation).where(ProductTranslation.product_id == product.id)
        )
    }
    category_names = {
        t.language: t.name
        for t in db.scalars(
            select(CategoryTranslation).where(
                CategoryTranslation.category_id == product.category_id
            )
        )
    }
    other = "en" if language == "am" else "am"
    each = family.of_products(db, [product]).get(product.id) or [
        family.Choice(offer, inventory, db.get_one(ProductVariant, offer.variant_id))
    ]
    lines = _choice_lines(product, each, shelf.away(db, [o.offer.id for o in each]), language)
    category = db.get(Category, product.category_id)
    photos = db.scalars(
        select(ProductImage)
        .where(
            ProductImage.product_id == product.id,
            ProductImage.kind == ImageKind.CATALOGUE.value,
            ProductImage.status != ImageStatus.REMOVED.value,
        )
        .order_by(ProductImage.position, ProductImage.created_at, ProductImage.id)
    )
    return {
        **row,
        "title_en": texts["en"].name if "en" in texts else "",
        "title_am": texts["am"].name if "am" in texts else "",
        "description_en": texts["en"].description if "en" in texts else "",
        "description_am": texts["am"].description if "am" in texts else "",
        "category_id": product.category_id,
        "category_name": category_names.get(language)
        or category_names.get(other)
        or (category.slug if category else ""),
        "most_per_order": offer.most_per_order,
        "warranty_months": offer.warranty_months,
        "warranty_note": offer.warranty_note,
        "delivers_by_seller_rider": offer.delivers_by_seller_rider,
        "delivers_by_partner_courier": offer.delivers_by_partner_courier,
        "offers_shop_collection": offer.offers_shop_collection,
        "own_town_only": offer.own_town_only,
        # What is in the shop now (D-185).
        "on_hand": sum(one["on_hand"] for one in lines),
        "differs_in": [
            {"kind": way.kind, "name": choices.name_of(way, language)}
            for way in choices.read(product.choices)
        ],
        "choices": lines if product.choices else [],
        "came_back": sizes.came_back(db, product, language),
        # A digital item (D-115): the file or link it hands over, to its shop.
        **digital.shop_view(db, offer),
        "photos": [
            {key: picture[key] for key in ("id", "status", "position", "thumb_url", "main_url")}
            | {
                "colour": image.colour,
                "colour_label": image.colour and choices.colour_called(image.colour, language),
            }
            for image, picture in (
                (image, image_selectors.one(image, viewer_user_id)) for image in photos
            )
        ],
    }


def staff_listings(
    db: Session, language: str, viewer_user_id: uuid.UUID, *, before: uuid.UUID | None, limit: int
) -> list[dict[str, Any]]:
    """Every shop's own listing, newest first (D-114): a listing goes live at
    once and staff look at it afterwards (PROVISIONAL P-114-4), taking it
    down with the usual take-down (D-032) when it breaks the rules."""
    query = _listing_query().order_by(Product.id.desc()).limit(limit)
    if before is not None:
        query = query.where(Product.id < before)
    rows = _listing_rows(db, list(db.execute(query).all()), language, viewer_user_id)
    # A listing's one offer is its owner's (`_listing_query`), so the offer
    # names the shop.
    stores = {
        store.seller_id: store
        for store in db.scalars(
            select(Store).where(Store.seller_id.in_({o.seller_id for _, _, o, _ in rows}))
        )
    }
    several = family.of_products(db, [product for _, product, _, _ in rows])
    its_offers = {
        product.id: {offer.id, *(one.offer.id for one in several.get(product.id, []))}
        for _, product, offer, _ in rows
    }
    targets = [(ReportTarget.PRODUCT.value, p.id) for _, p, _, _ in rows] + [
        (ReportTarget.OFFER.value, one) for each in its_offers.values() for one in each
    ]
    reports: dict[uuid.UUID, int] = {}
    if targets:
        for target_id, count in db.execute(
            select(Report.target_id, func.count())
            .where(
                Report.status == ReportStatus.OPEN.value,
                Report.target_id.in_([target_id for _, target_id in targets]),
                Report.target_type.in_((ReportTarget.PRODUCT.value, ReportTarget.OFFER.value)),
            )
            .group_by(Report.target_id)
        ):
            reports[target_id] = int(count)
    out = []
    for row, product, offer, _ in rows:
        store = stores[offer.seller_id]
        out.append(
            {
                key: row[key]
                for key in (
                    "product_id", "offer_id", "slug", "title", "status", "offer_status",
                    "price_santim", "unit", "made_to_order_days", "digital_delivery", "handmade",
                    "condition", "thumb_url", "shown_to_buyers", "created_at",
                )
            }
            | {
                "store_slug": store.slug,
                "store_name": store.name,
                "open_reports": reports.get(product.id, 0)
                + sum(reports.get(one, 0) for one in its_offers[product.id]),
            }
        )  # fmt: skip
    return out
