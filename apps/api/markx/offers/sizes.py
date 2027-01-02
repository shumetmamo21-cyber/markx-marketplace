"""A shop gives its product sizes and colours, changes them and counts them (D-209).

`put` says what a product comes in from now on: every size that is named is on sale, with its pieces
and its price, and one that is not named any more is taken out. What was there stays what it was: the
product keeps its link, photos, reviews and questions, and an order goes on with the size that it was
placed for. A product that had one version gets sizes the same way, and the one version is taken out.

A size that is taken out keeps only the pieces that orders hold. When such an order is called off, its
pieces are in the shop and count for nobody: the shop reads how many and adds them (`came_back`).
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.catalog import choices
from markx.catalog import service as catalog
from markx.catalog.choices import Differs
from markx.catalog.models import Product, ProductVariant
from markx.core.brand import BRAND
from markx.core.errors import Conflict, NotFound, PermissionDenied, ValidationFailed
from markx.offers import family, shelf
from markx.offers import service as offers
from markx.offers.models import Inventory, MovementReason, Offer, OfferStatus
from markx.search import service as search
from markx.sellers.models import Seller


@dataclass(frozen=True, slots=True)
class Size:
    """One size or colour as the shop wants it."""

    words: Sequence[str]
    # How many are in the shop; None: as many as before.
    quantity: int | None = None
    # A price of its own; None: the price of all.
    price_santim: int | None = None


@dataclass(frozen=True, slots=True)
class Terms:
    """What holds for every size alike."""

    condition: str
    price_santim: int
    warranty_months: int
    warranty_note: str | None
    delivers_by_seller_rider: bool
    delivers_by_partner_courier: bool
    offers_shop_collection: bool
    own_town_only: bool
    made_to_order_days: int | None
    status: str = OfferStatus.ACTIVE.value
    # All sizes together (D-215).
    most_per_order: int | None = None


def in_choices(
    db: Session, digital_delivery: str | None, ways: Sequence[Differs], each: Sequence[Size]
) -> tuple[list[Differs], list[Size]]:
    """The sizes and colours of a listing as they are kept; two empty lists: it has one version."""
    if not ways:
        if each:
            raise ValidationFailed(
                "choices_invalid",
                "Say what the choices differ in: size, colour or a word of your own.",
            )
        return [], []
    if digital_delivery is not None:
        raise ValidationFailed("choices_not_digital", "A digital item has no sizes or colours.")
    return checked(db, ways, each)


def checked(
    db: Session, ways: Sequence[Differs], sizes: Sequence[Size]
) -> tuple[list[Differs], list[Size]]:
    """The choices as they are kept. Nothing is changed by this."""
    ways = choices.checked_ways(ways)
    if not sizes:
        raise ValidationFailed("choices_missing", "Name at least one size, colour or other choice.")
    if len(sizes) > choices.CHOICES_MAX:
        raise ValidationFailed(
            "choices_too_many", f"One product has at most {choices.CHOICES_MAX} choices."
        )
    kept = [Size(choices.kept(ways, one.words), one.quantity, one.price_santim) for one in sizes]
    seen: set[str] = set()
    for one in kept:
        if (key := choices.key(one.words)) in seen:
            raise ValidationFailed(
                "choice_twice", "One choice is there twice.", details={"words": list(one.words)}
            )
        seen.add(key)
    refused = catalog.find_restricted_term(
        db, *(way.name for way in ways), *(word for one in kept for word in one.words)
    )
    if refused is not None:
        raise ValidationFailed(
            "restricted_goods",
            "This item is on the restricted-goods list and cannot be listed.",
            details={"term": refused.term, "field": "choices"},
        )
    return ways, kept


def put(
    db: Session, actor: Actor, seller: Seller, product: Product, ways: Sequence[Differs],
    sizes: Sequence[Size], terms: Terms,
) -> list[Offer]:  # fmt: skip
    """The product comes in exactly these from now on. `ways` empty: it has one version again, and
    `sizes` its one line. The caller holds the product and has checked the words (`checked`)."""
    now = datetime.now(UTC)
    before = {
        variant.attribute_key: variant
        for variant in db.scalars(
            select(ProductVariant).where(ProductVariant.product_id == product.id)
        )
    }
    sold: dict[uuid.UUID, Offer] = {}
    if before:
        its = list(
            db.scalars(
                select(Offer)
                .join(ProductVariant, ProductVariant.id == Offer.variant_id)
                .where(ProductVariant.product_id == product.id, Offer.seller_id == seller.id)
                .order_by(Offer.id)
                .with_for_update(key_share=True, of=Offer)
                .execution_options(populate_existing=True)
            )
        )
        if any(one.removed_by_staff_at is not None for one in its):
            raise PermissionDenied(
                "offer_removed_by_staff",
                f"{BRAND} staff took this listing down. Contact support to list it again.",
            )
        sold = {one.variant_id: one for one in its}
        _hold_counts(db, its)
    product.choices = choices.stored(ways) if ways else None
    out, named = [], set()
    for position, size in enumerate(sizes):
        key = choices.key(size.words) if ways else catalog.attribute_key({})
        variant = before.get(key)
        if variant is None:
            variant = ProductVariant(product_id=product.id, attribute_values={}, attribute_key=key)
            db.add(variant)
        variant.choice = list(size.words) if ways else None
        variant.position, variant.is_active = position, True
        db.flush()
        named.add(variant.id)
        out.append(_sells(db, actor, seller, variant, sold.get(variant.id), size, terms, now))
    for variant in before.values():
        if variant.id not in named and variant.is_active:
            variant.is_active = False
            _takes_out(db, actor, sold.get(variant.id))
    if any(size.quantity is not None for size in sizes):
        _counted_anew(db, actor, sold.values())
    # The price of all is one that some size has.
    if out and all(one.own_price for one in out):
        for one in out:
            one.own_price = one.price_santim != out[0].price_santim
    product.updated_at = now
    db.flush()
    search.queue_rebuild(db, [product.id])
    return out


def _sells(
    db: Session, actor: Actor, seller: Seller, variant: ProductVariant, offer: Offer | None,
    size: Size, terms: Terms, now: datetime,
) -> Offer:  # fmt: skip
    price = terms.price_santim if size.price_santim is None else size.price_santim
    counted = terms.made_to_order_days is None
    if offer is None or offer.status == OfferStatus.REMOVED:
        if counted and size.quantity is None:
            raise ValidationFailed(
                "choice_count_missing", "Say how many you have of each size or colour.",
                details={"words": list(size.words)},
            )  # fmt: skip
        offer = offers.create_offer(
            db, actor, seller,
            offers.OfferInput(
                variant_id=variant.id, condition=terms.condition, price_santim=price,
                quantity=(size.quantity or 0) if counted else 0,
                warranty_months=terms.warranty_months, warranty_note=terms.warranty_note,
                delivers_by_seller_rider=terms.delivers_by_seller_rider,
                delivers_by_partner_courier=terms.delivers_by_partner_courier,
                offers_shop_collection=terms.offers_shop_collection,
                own_town_only=terms.own_town_only, made_to_order_days=terms.made_to_order_days,
                most_per_order=terms.most_per_order,
            ),
            own_listing=True,
        )  # fmt: skip
    else:
        offers.change_price(db, actor, offer, price, now)
        if counted and size.quantity is not None:
            offers.set_in_shop(
                db, offer, size.quantity,
                reason=MovementReason.SELLER_ADJUST, actor_user_id=actor.user_id,
            )  # fmt: skip
    offer.own_price = size.price_santim is not None
    offer.status = (
        OfferStatus.PAUSED if terms.status == OfferStatus.PAUSED else OfferStatus.ACTIVE
    ).value
    # Every price and every count stood on the page that the shop has just sent.
    offer.price_confirmed_at = offer.stock_confirmed_at = now
    db.flush()
    return offer


def _takes_out(db: Session, actor: Actor, offer: Offer | None) -> None:
    if offer is None or offer.status == OfferStatus.REMOVED:
        return
    if not offer.unstocked:
        _only_what_is_held(db, actor, offer)
    offers.take_out(db, actor, offer)


def _only_what_is_held(db: Session, actor: Actor, offer: Offer) -> None:
    """What is free is counted under the sizes that are named now; what an order holds stays held."""
    inventory = db.scalar(select(Inventory).where(Inventory.offer_id == offer.id))
    assert inventory is not None, "an offer is always created with its inventory row"
    db.refresh(inventory, with_for_update=True)
    away = shelf.away(db, [offer.id]).get(offer.id, shelf.NOTHING).pieces
    offers.set_in_shop(
        db, offer, inventory.reserved - away,
        reason=MovementReason.SELLER_ADJUST, actor_user_id=actor.user_id,
    )  # fmt: skip


def _hold_counts(db: Session, its: Collection[Offer]) -> None:
    """The counts of all these offers, in the order in which everybody locks them: a cancelled order
    that gives two sizes back never waits for this while this waits for it."""
    db.scalars(
        select(Inventory)
        .where(Inventory.offer_id.in_([one.id for one in its]))
        .order_by(Inventory.offer_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).all()


def _counted_anew(db: Session, actor: Actor, its: Iterable[Offer]) -> None:
    """The shop has just said how many of each size it has. Pieces that came back of a size that is not
    sold any more are among them, or not in the shop: nobody is told of them again (`came_back`)."""
    for one in sorted(its, key=lambda each: each.id):
        if one.status == OfferStatus.REMOVED and not one.unstocked:
            _only_what_is_held(db, actor, one)


def terms_of(offer: Offer, price_santim: int) -> Terms:
    """What holds for a product as it is sold now."""
    return Terms(
        condition=offer.condition, price_santim=price_santim,
        warranty_months=offer.warranty_months, warranty_note=offer.warranty_note,
        delivers_by_seller_rider=offer.delivers_by_seller_rider,
        delivers_by_partner_courier=offer.delivers_by_partner_courier,
        offers_shop_collection=offer.offers_shop_collection, own_town_only=offer.own_town_only,
        made_to_order_days=offer.made_to_order_days, status=offer.status,
        most_per_order=offer.most_per_order,
    )  # fmt: skip


def count(
    db: Session, actor: Actor, seller: Seller, offer_id: uuid.UUID, counts: Mapping[uuid.UUID, int]
) -> None:
    """The shop has counted several sizes of one product: all of these numbers, or none (D-209)."""
    offers.require_trading(seller)
    its = {
        one.id: one for one in family.locked(db, offer_id, seller_id=seller.id, taken_out_too=True)
    }
    if not its or set(counts) - its.keys():
        raise NotFound("offer_not_found", "That offer was not found.")
    _hold_counts(db, its.values())
    now = datetime.now(UTC)
    for one in sorted(counts):
        if its[one].status == OfferStatus.REMOVED:
            raise Conflict("offer_removed", "That offer was removed. Create it again to relist.")
        offers.set_in_shop(
            db, its[one], counts[one],
            reason=MovementReason.SELLER_ADJUST, actor_user_id=actor.user_id,
        )  # fmt: skip
        its[one].stock_confirmed_at = now
    _counted_anew(db, actor, its.values())
    db.flush()


def count_by_one(db: Session, actor: Actor, seller: Seller, offer_id: uuid.UUID, by: int) -> None:
    """One piece more or less of one size, counted from what is in the shop at this moment."""
    offers.require_trading(seller)
    its = family.locked(db, offer_id, seller_id=seller.id, taken_out_too=True)
    if not its:
        raise NotFound("offer_not_found", "That offer was not found.")
    offer = its[0]
    if offer.status == OfferStatus.REMOVED:
        raise Conflict("offer_removed", "That offer was removed. Create it again to relist.")
    _hold_counts(db, its)
    inventory = db.scalar(
        select(Inventory)
        .where(Inventory.offer_id == offer.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert inventory is not None, "an offer is always created with its inventory row"
    away = shelf.away(db, [offer.id]).get(offer.id, shelf.NOTHING).pieces
    offers.set_in_shop(
        db, offer, max(inventory.on_hand - away + by, 0),
        reason=MovementReason.SELLER_ADJUST, actor_user_id=actor.user_id,
    )  # fmt: skip
    if by > 0:
        _added(db, actor, its)
    offer.stock_confirmed_at = datetime.now(UTC)
    db.flush()


def _added(db: Session, actor: Actor, its: Iterable[Offer]) -> None:
    """One piece more of a size. Where one of a size that is not sold any more had come back, it is that
    one: the shop was asked to add it to the right size (`came_back`), and is not told of it again."""
    for one in sorted(its, key=lambda each: each.id):
        if one.status != OfferStatus.REMOVED or one.unstocked:
            continue
        inventory = db.get_one(Inventory, one.id)
        if inventory.on_hand > inventory.reserved:
            away = shelf.away(db, [one.id]).get(one.id, shelf.NOTHING).pieces
            offers.set_in_shop(
                db, one, inventory.on_hand - away - 1,
                reason=MovementReason.SELLER_ADJUST, actor_user_id=actor.user_id,
            )  # fmt: skip
            return


def came_back(db: Session, product: Product, language: str) -> list[dict[str, Any]]:
    """Pieces of sizes that are not sold any more, of orders that were called off since: they are in
    the shop, and no size counts them."""
    if product.choices is None:
        return []
    rows = db.execute(
        select(ProductVariant, Inventory.on_hand - Inventory.reserved)
        .join(Offer, Offer.variant_id == ProductVariant.id)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .where(
            ProductVariant.product_id == product.id,
            ~ProductVariant.is_active,
            Offer.status == OfferStatus.REMOVED,
            Inventory.on_hand > Inventory.reserved,
        )
        .order_by(ProductVariant.position, ProductVariant.id)
    ).all()
    return [
        {
            "label": choices.label(product.choices, variant.choice, language)
            if variant.choice is not None
            else "",
            "pieces": pieces,
        }
        for variant, pieces in rows
    ]


def note_put(db: Session, actor: Actor, product: Product, before: Any) -> None:
    after = {
        "choices": product.choices,
        "sizes": [
            variant.choice
            for variant in db.scalars(
                select(ProductVariant)
                .where(ProductVariant.product_id == product.id, ProductVariant.is_active)
                .order_by(ProductVariant.position)
            )
        ],
    }
    record_by(
        db, actor, "listing.choices", "product", product.id, before={"choices": before}, after=after
    )
