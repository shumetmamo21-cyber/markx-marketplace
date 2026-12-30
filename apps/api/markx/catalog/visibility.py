"""Which products a buyer sees: one rule, used everywhere (D-113).

The founder's decision: **a buyer must always see a photo.** So a product is
shown to buyers only when it is approved **and** has at least one catalogue
picture that is ready (rendered by the worker; D-062). **A shop's own listing**
(D-114) stands and falls with its shop: it is hidden, with its words and its
photos, while staff have taken it down and while its shop does not trade
(D-133); before that only its price and its "Buy" went. Every buyer-facing
query asks this module, never `Product.status` alone: the product page, its
offers, pictures, reviews and price history, search and categories, a
store's price list, the cart, checkout, "order again" and reports.

A product approved before D-113 without a photo stays approved (nothing is
changed or deleted) but is hidden until a ready photo exists; staff see a
list of them (`staff_products(..., missing_photo=True)`). Removing the last
photo of an approved product hides it the same way.

Approving needs less than showing: a picture still being prepared counts
(`APPROVABLE_PHOTO_STATUSES`), so staff can upload a photo and approve at
once; the product appears to buyers when the worker has rendered it, a few
seconds later. The database refuses an approval without one
(`trg_products_approved_with_photo`, migration 0025).
"""

from __future__ import annotations

import uuid
from functools import cache
from typing import Any

from sqlalchemy import CTE, ColumnElement, and_, exists, func, or_, select
from sqlalchemy.orm import Session, aliased

from markx.catalog.models import (
    ImageKind,
    ImageStatus,
    Product,
    ProductImage,
    ProductStatus,
    ProductVariant,
)
from markx.offers.models import Offer, OfferStatus
from markx.sellers.models import Seller, SellerStatus

# A picture that counts for approval: uploaded and not failed or removed.
APPROVABLE_PHOTO_STATUSES = (ImageStatus.PROCESSING.value, ImageStatus.READY.value)


def has_ready_photo(product_id: Any = Product.id) -> ColumnElement[bool]:
    """True where the product has a ready catalogue picture (a buyer sees it)."""
    return exists().where(
        ProductImage.product_id == product_id,
        ProductImage.kind == ImageKind.CATALOGUE.value,
        ProductImage.status == ImageStatus.READY.value,
        # Its public copies are out while staff have the listing down, and for a
        # moment after they give it back (D-137).
        ProductImage.public_copies_removed_at.is_(None),
    )


# The conditions below are the same for everybody and never change, and to build one takes longer
# than to ask the database with it. So each is built once (D-170). They have tables of their own
# under other names, so one may stand in any question, also twice.


@cache
def listing_may_show() -> ColumnElement[bool]:
    """A shop's own listing may show while its shop trades and staff have not
    taken it down; every other product always may. A condition on `Product`."""
    # Aliases: the query around it often reads the same tables for itself.
    shop, version, offer = aliased(Seller), aliased(ProductVariant), aliased(Offer)
    trades = exists().where(
        shop.id == Product.owner_seller_id, shop.status == SellerStatus.ACTIVE.value
    )
    taken_down = exists().where(
        version.product_id == Product.id,
        offer.variant_id == version.id,
        offer.removed_by_staff_at.is_not(None),
    )
    return or_(Product.owner_seller_id.is_(None), and_(trades, ~taken_down))


@cache
def off_sale_for_old_prices() -> ColumnElement[bool]:
    """Nobody can order it now, because its shops did not confirm their prices (D-029,
    D-139). A link that is sent shows no photo of it and no list for search engines names
    it (D-144). PROVISIONAL (P-144-1): its page stays, without a price. A condition on
    `Product`."""

    def offered(status: OfferStatus) -> ColumnElement[bool]:
        version, offer = aliased(ProductVariant), aliased(Offer)
        return exists().where(
            version.product_id == Product.id,
            offer.variant_id == version.id,
            offer.status == status.value,
        )

    return and_(offered(OfferStatus.STALE), ~offered(OfferStatus.ACTIVE))


@cache
def shown_to_buyers() -> ColumnElement[bool]:
    """The SQL condition for "a buyer may see this product" (on `Product`)."""
    return and_(
        Product.status == ProductStatus.APPROVED.value,
        has_ready_photo(Product.id),
        listing_may_show(),
    )


def all_shown() -> CTE:
    """Every product that a buyer may see, for a count of all of them: PostgreSQL goes through them
    once, and then through what is counted. Asked for each offer or each entry of the search anew it
    took three times as long (D-193)."""
    return (
        select(Product.id)
        .where(shown_to_buyers())
        .cte("shown")
        .prefix_with("materialized", dialect="postgresql")
    )


@cache
def on_a_card() -> ColumnElement[bool]:
    """A link to it that somebody sends shows its photo, and the list of public pages
    names it (D-141, D-144). A condition on `Product`."""
    return and_(shown_to_buyers(), ~off_sale_for_old_prices())


def is_shown(db: Session, product: Product) -> bool:
    """The same rule for one product already loaded."""
    return product.id in shown_ids(db, {product.id})


def shown_ids(db: Session, product_ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these products a buyer may see."""
    if not product_ids:
        return set()
    return set(db.scalars(select(Product.id).where(Product.id.in_(product_ids), shown_to_buyers())))


def approvable_photo_count(db: Session, product_id: uuid.UUID) -> int:
    """Catalogue pictures that count for approving this product."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(ProductImage)
            .where(
                ProductImage.product_id == product_id,
                ProductImage.kind == ImageKind.CATALOGUE.value,
                ProductImage.status.in_(APPROVABLE_PHOTO_STATUSES),
            )
        )
        or 0
    )
