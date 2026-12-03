"""A shop's own listing: anything legal, from a phone (D-114, the founder's
request of 3 December 2026, part 2).

The shared catalogue stays for standard products, where one page compares
every shop's price. Beside it, a shop lists **anything legal** in its own
words: used, handmade and made-to-order items included. A listing is a
product owned by that shop (`products.owner_seller_id`) with one version and
one offer, the shop's own. Because it is an ordinary offer, it is found,
ordered, cancelled, reviewed and reported exactly like any other, with the
same rules, limits and permissions (the not-your-own-shop rule included):
no order, review or report path needed to change.

What a listing needs (the founder's list): a title, a category, the
condition, a description, a price, a stock count **or** "made to order" with
the days needed, at least one photo, and the ways the buyer can receive it.
English is enough; Amharic is optional (the English text is shown in both
languages until the shop adds its own Amharic). The shop confirms it has
read the list of things never sold, and the restricted-goods check refuses
an obviously banned listing (`restricted_goods`).

A listing goes live at once and is moderated afterwards (PROVISIONAL
P-114-4): staff see every new listing, take a listing down (the existing
take-down) or archive it. Like every product, it is shown to buyers only
once a photo is ready (D-113).

A listing may be a **digital item** (D-115, part 3): a file MarkX keeps, a
licence key or code, or the shop's own download link (`markx.offers.digital`).
It is new, never made to order, never carried and has no stock count. A file
listing waits, paused, until its file is added (its own upload, because the
file may be as large as the proxy's whole upload limit); a link listing
takes its link here.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.catalog import service as catalog
from markx.catalog.models import Product, ProductStatus, ProductTranslation, ProductVariant
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.images import service as images
from markx.offers import digital
from markx.offers import service as offers
from markx.offers.models import Condition, DigitalDelivery, Offer, OfferStatus
from markx.sellers.models import Seller


@dataclass(frozen=True, slots=True)
class ListingInput:
    category_id: uuid.UUID
    title_en: str
    description_en: str
    condition: str
    price_santim: int
    quantity: int = 0
    made_to_order_days: int | None = None
    title_am: str | None = None
    description_am: str | None = None
    handmade: bool = False
    warranty_months: int = 0
    warranty_note: str | None = None
    delivers_by_seller_rider: bool = False
    delivers_by_partner_courier: bool = False
    offers_shop_collection: bool = True
    # A digital item (D-115): "file", "key" or "link"; the link itself for "link".
    digital_delivery: str | None = None
    digital_link: str | None = None


def _text(value: str | None) -> str:
    return (value or "").strip()


def create_listing(
    db: Session, actor: Actor, seller: Seller, data: ListingInput, photos: list[bytes]
) -> Offer:
    """Create, publish and offer a shop's own listing in one step. Nothing is
    created when anything is refused."""
    offers.require_trading(seller)
    # Everything that can be checked first is checked before anything is
    # created or any photo stored: a used item needs verification level 2,
    # as for any offer (PROVISIONAL F-04).
    offers.check_condition(seller, data.condition)
    offers.check_made_to_order_days(data.made_to_order_days)
    kind = data.digital_delivery
    digital.check_kind(kind)
    link = None
    if kind is not None:
        # A digital item (D-115): new, not made to order, nothing carried, no
        # stock. The delivery choices of a carried item do not apply.
        if data.condition != Condition.NEW:
            raise ValidationFailed("digital_is_new", "A digital item is always new.")
        if data.made_to_order_days is not None:
            raise ValidationFailed(
                "digital_not_made_to_order", "A digital item is not made to order."
            )
        if kind == DigitalDelivery.LINK:
            link = digital.check_link(data.digital_link)
        elif data.digital_link:
            raise ValidationFailed(
                "digital_link_not_accepted", "A download link is given only for a link listing."
            )
    else:
        if data.digital_link:
            raise ValidationFailed(
                "digital_link_not_accepted", "A download link is given only for a link listing."
            )
        offers.check_delivery(
            data.delivers_by_seller_rider, data.delivers_by_partner_courier,
            data.offers_shop_collection,
        )  # fmt: skip
        if data.made_to_order_days is None and data.quantity < 1:
            raise ValidationFailed(
                "stock_or_made_to_order", "Say how many you have, or choose made to order."
            )
    title_en, description_en = _text(data.title_en), _text(data.description_en)
    if not title_en:
        raise ValidationFailed("title_required", "Give the item a title.")
    images.require_proposal_photos(db, photos)
    product = catalog.create_product(
        db, actor, category_id=data.category_id,
        name_en=title_en, name_am=_text(data.title_am) or title_en,
        description_en=description_en,
        description_am=_text(data.description_am) or description_en,
        status=ProductStatus.DRAFT, owner_seller_id=seller.id, handmade=data.handmade,
    )  # fmt: skip
    images.add_proposal_photos(db, actor, product, photos)
    catalog.publish_listing(db, actor, product)
    variant = db.scalar(select(ProductVariant).where(ProductVariant.product_id == product.id))
    assert variant is not None, "a new listing has its one version"
    unstocked = data.made_to_order_days is not None or kind is not None
    offer = offers.create_offer(
        db, actor, seller,
        offers.OfferInput(
            variant_id=variant.id, condition=data.condition, price_santim=data.price_santim,
            # Made to order or digital: nothing is on the shelf, and no stock is held.
            quantity=0 if unstocked else data.quantity,
            warranty_months=data.warranty_months, warranty_note=data.warranty_note,
            delivers_by_seller_rider=kind is None and data.delivers_by_seller_rider,
            delivers_by_partner_courier=kind is None and data.delivers_by_partner_courier,
            offers_shop_collection=kind is None and data.offers_shop_collection,
            made_to_order_days=data.made_to_order_days,
            digital_delivery=kind,
        ),
        own_listing=True,
    )  # fmt: skip
    if kind == DigitalDelivery.LINK:
        digital.set_link(db, actor, offer, link)
    elif kind == DigitalDelivery.FILE:
        # On sale once its file is added (`digital.set_file`).
        offer.status = OfferStatus.PAUSED.value
        db.flush()
    record_by(
        db, actor, "listing.create", "product", product.id,
        after={"seller_id": str(seller.id), "offer_id": str(offer.id), "slug": product.slug,
               "made_to_order_days": data.made_to_order_days, "handmade": data.handmade,
               "photos": len(photos), "digital_delivery": kind},
    )  # fmt: skip
    return offer


def set_listing_file(
    db: Session, actor: Actor, seller: Seller, product_id: uuid.UUID, data: bytes,
    file_name: str | None,
) -> Product:  # fmt: skip
    """The file a file listing sells (D-115): the first puts it on sale, a
    later one replaces it for orders released from now on."""
    offers.require_trading(seller)
    product = own_listing(db, seller.id, product_id)
    if product.status != ProductStatus.APPROVED:
        raise Conflict("listing_not_editable", "This listing was taken down and cannot be changed.")
    digital.set_file(db, actor, listing_offer(db, product), data, file_name)
    return product


def set_listing_link(
    db: Session, actor: Actor, seller: Seller, product_id: uuid.UUID, link: str
) -> Product:
    """A new download link for a link listing (D-115), for orders released
    from now on."""
    offers.require_trading(seller)
    product = own_listing(db, seller.id, product_id)
    if product.status != ProductStatus.APPROVED:
        raise Conflict("listing_not_editable", "This listing was taken down and cannot be changed.")
    digital.set_link(db, actor, listing_offer(db, product), link)
    return product


def own_listing(db: Session, seller_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    """The shop's own listing; another shop's, or a shared product, looks like
    nothing at all."""
    product = db.scalar(
        select(Product)
        .where(Product.id == product_id, Product.owner_seller_id == seller_id)
        .with_for_update(key_share=True)
    )
    if product is None:
        raise NotFound("listing_not_found", "That listing was not found.")
    return product


def listing_offer(db: Session, product: Product) -> Offer:
    offer = db.scalar(
        select(Offer)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(ProductVariant.product_id == product.id, Offer.seller_id == product.owner_seller_id)
        .with_for_update(key_share=True)
    )
    assert offer is not None, "a shop's own listing always has its offer"
    return offer


@dataclass(frozen=True, slots=True)
class ListingChanges:
    """Only the fields named in `fields` change; `made_to_order_days` None
    there means "no longer made to order"."""

    fields: frozenset[str]
    title_en: str | None = None
    title_am: str | None = None
    description_en: str | None = None
    description_am: str | None = None
    handmade: bool | None = None
    made_to_order_days: int | None = None


def update_listing(
    db: Session, actor: Actor, seller: Seller, product_id: uuid.UUID, changes: ListingChanges
) -> Product:
    """The shop edits its own listing's words, the handmade mark and "made to
    order". Price, stock, delivery and pausing use the offer's own routes."""
    offers.require_trading(seller)
    product = own_listing(db, seller.id, product_id)
    if product.status != ProductStatus.APPROVED:
        raise Conflict("listing_not_editable", "This listing was taken down and cannot be changed.")
    offer = listing_offer(db, product)
    if offer.status == OfferStatus.REMOVED:
        raise Conflict("listing_not_editable", "This listing was taken down and cannot be changed.")
    texts = {
        row.language: row
        for row in db.scalars(
            select(ProductTranslation).where(ProductTranslation.product_id == product.id)
        )
    }
    fields = changes.fields
    if fields & {"title_en", "title_am", "description_en", "description_am"}:
        title_en = _text(changes.title_en) if "title_en" in fields else texts["en"].name
        description_en = (
            _text(changes.description_en) if "description_en" in fields else texts["en"].description
        )
        if not title_en:
            raise ValidationFailed("title_required", "Give the item a title.")
        title_am = (
            _text(changes.title_am) if "title_am" in fields else texts["am"].name
        ) or title_en
        description_am = (
            _text(changes.description_am) if "description_am" in fields else texts["am"].description
        ) or description_en
        catalog.update_product_text(
            db, actor, product.id, name_am=title_am, name_en=title_en,
            description_am=description_am, description_en=description_en,
        )  # fmt: skip
    before = {"handmade": product.handmade, "made_to_order_days": offer.made_to_order_days}
    if "handmade" in fields and changes.handmade is not None:
        product.handmade = changes.handmade
    if "made_to_order_days" in fields:
        offers.check_made_to_order_days(changes.made_to_order_days)
        if offer.digital_delivery is not None and changes.made_to_order_days is not None:
            raise ValidationFailed(
                "digital_not_made_to_order", "A digital item is not made to order."
            )
        offer.made_to_order_days = changes.made_to_order_days
    db.flush()
    after = {"handmade": product.handmade, "made_to_order_days": offer.made_to_order_days}
    if after != before:
        record_by(db, actor, "listing.update", "product", product.id, before=before, after=after)
    return product


def end_listing(db: Session, actor: Actor, seller: Seller, product_id: uuid.UUID) -> Product:
    """The shop ends its own listing: its offer is removed and the listing
    archived, so it leaves search and its page. Orders already placed go on
    as before."""
    offers.require_trading(seller)
    product = own_listing(db, seller.id, product_id)
    offer = listing_offer(db, product)
    if offer.status != OfferStatus.REMOVED:
        offers.remove_offer(db, actor, seller, offer.id)
    if product.status == ProductStatus.APPROVED:
        before = {"status": product.status}
        product.status = ProductStatus.ARCHIVED.value
        db.flush()
        record_by(
            db, actor, "listing.end", "product", product.id,
            before=before, after={"status": product.status},
        )  # fmt: skip
    return product
