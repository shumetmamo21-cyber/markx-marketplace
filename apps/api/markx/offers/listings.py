"""A shop's own listing: anything legal, from a phone (D-114, the founder's
request of 3 December 2026, part 2).

The shared catalogue stays for standard products, where one page compares
every shop's price. Beside it, a shop lists **anything legal** in its own
words: used, handmade and made-to-order items included. A listing is a
product owned by that shop (`products.owner_seller_id`) with one version and
one offer, the shop's own. In several sizes or colours (D-209, `sizes`) it has a
version and an offer for each of them. Because it is an ordinary offer, it is found,
ordered, cancelled, reviewed and reported exactly like any other, with the
same rules, limits and permissions (the not-your-own-shop rule included):
no order, review or report path needed to change.

What a listing needs (the founder's list): a title, a category, the
condition, a description, a price, a stock count **or** "made to order" with
the days needed, at least one photo, and the ways the buyer can receive it.
One language is enough, Amharic or English (D-147): the words given are shown in
both until the shop adds the other. Both rows of `product_translations` are
always there, and a copy is known by being equal; when the words given are
corrected, their copy follows (`_both`). The shop confirms it has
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
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.catalog import service as catalog
from markx.catalog.choices import Differs, colour_kept
from markx.catalog.models import (
    ImageKind,
    ImageStatus,
    Product,
    ProductImage,
    ProductStatus,
    ProductTranslation,
    ProductVariant,
)
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.ethiopic import detect_script, written_in
from markx.images import service as images
from markx.offers import digital, family, sizes
from markx.offers import service as offers
from markx.offers.models import Condition, DigitalDelivery, Offer, OfferStatus
from markx.sellers.models import Seller


@dataclass(frozen=True, slots=True)
class ListingInput:
    category_id: uuid.UUID
    condition: str
    price_santim: int
    quantity: int = 0
    made_to_order_days: int | None = None
    # Each in one language at least.
    title_en: str | None = None
    title_am: str | None = None
    description_en: str | None = None
    description_am: str | None = None
    handmade: bool = False
    warranty_months: int = 0
    warranty_note: str | None = None
    delivers_by_seller_rider: bool = False
    delivers_by_partner_courier: bool = False
    offers_shop_collection: bool = True
    own_town_only: bool = False
    # A digital item (D-115): "file", "key" or "link"; the link itself for "link".
    digital_delivery: str | None = None
    digital_link: str | None = None
    # The number of the form it was sent from, so that it arrives once (D-147).
    key: str | None = None
    # It comes in several sizes or colours (D-209): what they differ in, and each with its pieces.
    # Then `quantity` counts for nothing.
    differs_in: Sequence[Differs] = ()
    choices: Sequence[sizes.Size] = ()
    # The colour that each photo shows, in the order of the photos.
    photo_colours: Sequence[str | None] = ()


def _text(value: str | None) -> str:
    return (value or "").strip()


def _both(
    now: tuple[str, str] | None, english: str | None, amharic: str | None, *, missing: tuple[str, str]
) -> tuple[str, str]:  # fmt: skip
    """A title or a description in English and in Amharic, from what the shop sent (None:
    it sent nothing for that language, so what it gave before stays). The language that has
    no words of its own takes the other's."""
    had_en, had_am = now or ("", "")
    in_english = had_en if english is None else _text(english)
    in_amharic = had_am if amharic is None else _text(amharic)
    if had_en == had_am and (english is None) != (amharic is None):
        # One text for both so far, and one language was sent. English words for an Amharic
        # text, or Amharic ones for an English text, are its translation: what was there stays
        # for its own readers. Anything else is that text corrected, and its copy follows.
        sent, language = (in_amharic, "am") if english is None else (in_english, "en")
        was = "am" if detect_script(had_en) == "ethiopic" else "en"
        if not (sent and written_in(sent) == language != was):
            in_english = in_amharic = sent
    if not in_english and not in_amharic:
        raise ValidationFailed(*missing)
    return in_english or in_amharic, in_amharic or in_english


_NO_TITLE = ("title_required", "Give the item a title.")
_NO_DESCRIPTION = ("description_required", "Say a few words about the item.")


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
    ways, each = _in_choices(db, kind, data.differs_in, data.choices)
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
        pieces = (
            sum(one.quantity or 0 for one in data.choices) if data.differs_in else data.quantity
        )
        if data.made_to_order_days is None and pieces < 1:
            raise ValidationFailed(
                "stock_or_made_to_order", "Say how many you have, or choose made to order."
            )
    title_en, title_am = _both(None, data.title_en, data.title_am, missing=_NO_TITLE)
    description_en, description_am = _both(
        None, data.description_en, data.description_am, missing=_NO_DESCRIPTION
    )
    images.require_proposal_photos(db, photos)
    product = catalog.create_product(
        db, actor, category_id=data.category_id,
        name_en=title_en, name_am=title_am,
        description_en=description_en, description_am=description_am,
        status=ProductStatus.DRAFT, owner_seller_id=seller.id, handmade=data.handmade,
        listing_key=data.key,
    )  # fmt: skip
    shown = images.add_proposal_photos(db, actor, product, photos)
    for photo, colour in zip(shown, data.photo_colours, strict=False):
        photo.colour = colour_kept(colour) if colour and ways else None
    catalog.publish_listing(db, actor, product)
    variant = db.scalar(select(ProductVariant).where(ProductVariant.product_id == product.id))
    assert variant is not None, "a new listing has its one version"
    if ways:
        # Nobody has sold or seen the one version yet.
        db.delete(variant)
        db.flush()
        offer = sizes.put(
            db, actor, seller, product, ways, each,
            sizes.Terms(
                condition=data.condition, price_santim=data.price_santim,
                warranty_months=data.warranty_months, warranty_note=data.warranty_note,
                delivers_by_seller_rider=data.delivers_by_seller_rider,
                delivers_by_partner_courier=data.delivers_by_partner_courier,
                offers_shop_collection=data.offers_shop_collection,
                own_town_only=data.own_town_only, made_to_order_days=data.made_to_order_days,
            ),
        )[0]  # fmt: skip
        _note_created(db, actor, seller, product, offer, data, len(photos))
        return offer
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
            own_town_only=kind is None and data.own_town_only,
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
    _note_created(db, actor, seller, product, offer, data, len(photos))
    return offer


def _note_created(
    db: Session, actor: Actor, seller: Seller, product: Product, offer: Offer, data: ListingInput,
    photos: int,
) -> None:  # fmt: skip
    record_by(
        db, actor, "listing.create", "product", product.id,
        after={"seller_id": str(seller.id), "offer_id": str(offer.id), "slug": product.slug,
               "made_to_order_days": data.made_to_order_days, "handmade": data.handmade,
               "photos": photos, "digital_delivery": data.digital_delivery,
               **({"choices": len(data.choices)} if product.choices else {})},
    )  # fmt: skip


def _in_choices(
    db: Session, digital_delivery: str | None, ways: Sequence[Differs], each: Sequence[sizes.Size]
) -> tuple[list[Differs], list[sizes.Size]]:
    """Its sizes and colours (D-209) as they are kept; two empty lists: it has one version."""
    if not ways:
        if each:
            raise ValidationFailed(
                "choices_invalid",
                "Say what the choices differ in: size, colour or a word of your own.",
            )
        return [], []
    if digital_delivery is not None:
        raise ValidationFailed("choices_not_digital", "A digital item has no sizes or colours.")
    return sizes.checked(db, ways, each)


def set_choices(
    db: Session, actor: Actor, seller: Seller, product_id: uuid.UUID, *,
    differs_in: Sequence[Differs], choices: Sequence[sizes.Size], quantity: int | None = None,
    price_santim: int | None = None,
) -> Product:  # fmt: skip
    """The sizes and colours that the product has from now on (D-209), also one that had none; or
    none any more, and then `quantity` pieces of its one version."""
    offers.require_trading(seller)
    product = own_listing(db, seller.id, product_id)
    offer = listing_offer(db, product)
    if product.status != ProductStatus.APPROVED or offer.status == OfferStatus.REMOVED:
        raise Conflict("listing_not_editable", "This listing was taken down and cannot be changed.")
    ways, each = _in_choices(db, offer.digital_delivery, differs_in, choices)
    if not ways:
        each = [sizes.Size((), quantity)]
    common = db.scalar(
        select(Offer.price_santim)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(
            ProductVariant.product_id == product.id,
            Offer.status != OfferStatus.REMOVED,
            ~Offer.own_price,
        )
        .limit(1)
    )
    price = price_santim or common or offer.price_santim
    before = product.choices
    sizes.put(db, actor, seller, product, ways, each, sizes.terms_of(offer, price))
    sizes.note_put(db, actor, product, before)
    return product


def count_choices(
    db: Session, actor: Actor, seller: Seller, product_id: uuid.UUID, counts: dict[uuid.UUID, int]
) -> Product:
    """How many of each size are in the shop now (D-209): all of these numbers, or none."""
    offers.require_trading(seller)
    product = own_listing(db, seller.id, product_id)
    sizes.count(db, actor, seller, listing_offer(db, product).id, counts)
    return product


def set_photo_colour(
    db: Session, seller: Seller, product_id: uuid.UUID, image_id: uuid.UUID, colour: str | None
) -> Product:
    """The colour that a photo of the product shows (D-209): its page shows it when a buyer chooses
    that colour."""
    offers.require_trading(seller)
    product = own_listing(db, seller.id, product_id)
    image = db.scalar(
        select(ProductImage)
        .where(
            ProductImage.id == image_id,
            ProductImage.product_id == product.id,
            ProductImage.kind == ImageKind.CATALOGUE,
            ProductImage.status != ImageStatus.REMOVED,
        )
        .with_for_update()
    )
    if image is None:
        raise NotFound("image_not_found", "That picture was not found.")
    image.colour = colour_kept(colour) if colour else None
    db.flush()
    return product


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
    """Its offer, held; of a product in several sizes the one that stands for all of them (D-209)."""
    offer_id = db.scalar(
        select(Offer.id)
        .join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(
            Product.id == product.id,
            Offer.seller_id == product.owner_seller_id,
            family.stands_for_all(),
        )
    )
    offer = family.locked(db, offer_id)[0] if offer_id is not None else None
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

        def sent(field: str) -> str | None:
            return _text(getattr(changes, field)) if field in fields else None

        title_en, title_am = _both(
            (texts["en"].name, texts["am"].name),
            sent("title_en"), sent("title_am"), missing=_NO_TITLE,
        )  # fmt: skip
        description_en, description_am = _both(
            (texts["en"].description, texts["am"].description),
            sent("description_en"), sent("description_am"), missing=_NO_DESCRIPTION,
        )  # fmt: skip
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
        for one in family.locked(db, offer.id):
            one.made_to_order_days = changes.made_to_order_days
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
