"""Reading product pictures (blueprint D.5, F.6; D-062)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from markx.catalog import visibility
from markx.catalog.choices import colour_of
from markx.catalog.models import ImageKind, ImageStatus, Product, ProductImage, ProductVariant
from markx.catalog.selectors import resolve_merged
from markx.core import settings_store
from markx.core.errors import NotFound
from markx.core.storage import public_url
from markx.images.copies import taken_down_with_its_listing
from markx.images.service import main_key, taken_down_url, thumb_key
from markx.saying_no import hidden
from markx.sellers.models import Seller, SellerStatus, Store
from markx.sellers.selectors import named_stores


def _urls(image: ProductImage, viewer_user_id: uuid.UUID | None = None) -> dict[str, str | None]:
    if image.status != ImageStatus.READY:
        return {"thumb_url": None, "main_url": None}
    if image.public_copies_removed_at is not None:
        # Staff took its listing down (D-137): only they and its shop see it.
        own = taken_down_url(image, viewer_user_id) if viewer_user_id else None
        return {"thumb_url": own, "main_url": own}
    return {"thumb_url": public_url(thumb_key(image)), "main_url": public_url(main_key(image))}


def public_images(db: Session, slug: str) -> dict[str, Any]:
    """The pictures a buyer sees on a product page: ready catalogue pictures
    in their order, then ready real photos of stores that are trading and
    may publish (the same rule as offers). A merged product shows its
    survivor's pictures; anything a buyer may not see (not approved, or
    without a ready photo: D-113) is "not found"."""
    not_found = NotFound("product_not_found", "That product was not found.")
    product = db.scalar(select(Product).where(Product.slug == slug))
    if product is None:
        raise not_found
    product = resolve_merged(db, product)
    if not visibility.is_shown(db, product):
        raise not_found
    catalogue = list(
        db.scalars(
            select(ProductImage)
            .where(
                ProductImage.product_id == product.id,
                ProductImage.kind == ImageKind.CATALOGUE,
                ProductImage.status == ImageStatus.READY,
                ProductImage.public_copies_removed_at.is_(None),
            )
            .order_by(ProductImage.position, ProductImage.created_at, ProductImage.id)
        )
    )
    min_level = settings_store.get_int(db, "sellers.min_level_to_publish")
    real = db.execute(
        select(ProductImage, Store.slug)
        .join(Seller, Seller.id == ProductImage.seller_id)
        .join(Store, Store.seller_id == Seller.id)
        .where(
            ProductImage.product_id == product.id,
            ProductImage.kind == ImageKind.SELLER_REAL_PHOTO,
            ProductImage.status == ImageStatus.READY,
            ProductImage.public_copies_removed_at.is_(None),
            ~taken_down_with_its_listing(),
            Seller.status == SellerStatus.ACTIVE,
            Seller.verification_level >= min_level,
            hidden.not_hidden(db, Seller.id),
        )
        .order_by(ProductImage.created_at, ProductImage.id)
    ).all()
    return {
        "product_slug": product.slug,
        "catalogue": [
            {
                "id": i.id,
                "width": i.width,
                "height": i.height,
                "colour": i.colour,
                **_urls(i),
            }
            for i in catalogue
        ],
        "real_photos": [
            {"id": i.id, "store_slug": store, "width": i.width, "height": i.height, **_urls(i)}
            for i, store in real
        ],
        "stores": named_stores(db, {store for _image, store in real}),
        "on_a_card": db.scalar(
            select(Product.id).where(Product.id == product.id, visibility.on_a_card())
        )
        is not None,
    }


def first_thumbnails(db: Session, product_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Each product's first ready catalogue picture as a thumbnail link, for
    the product card (D.9), the cart, checkout and orders (D-113). Products
    without one are left out."""
    return {image.product_id: public_url(thumb_key(image)) for image in _first(db, product_ids)}


def _of_choices(db: Session, variant_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, ProductImage]:
    """For what somebody has chosen, by its version: the first photo of its colour, where the shop said
    which photo shows it (D-209), else the product's first one. Red shoes in a cart are red."""
    chosen = db.execute(
        select(ProductVariant.id, ProductVariant.product_id, ProductVariant.choice, Product.choices)
        .join(Product, Product.id == ProductVariant.product_id)
        .where(ProductVariant.id.in_(set(variant_ids)))
    ).all()
    first = {one.product_id: one for one in _first(db, sorted({row.product_id for row in chosen}))}
    colours = {row.id: colour_of(row.choices, row.choice) for row in chosen}
    of_colour: dict[tuple[uuid.UUID, str | None], ProductImage] = {}
    with_colour = {row.product_id for row in chosen if colours[row.id]}
    if with_colour:
        for image in db.scalars(
            select(ProductImage)
            .where(
                ProductImage.product_id.in_(with_colour),
                ProductImage.colour.is_not(None),
                ProductImage.kind == ImageKind.CATALOGUE,
                ProductImage.status == ImageStatus.READY,
                ProductImage.public_copies_removed_at.is_(None),
            )
            .order_by(ProductImage.position, ProductImage.created_at, ProductImage.id)
        ):
            of_colour.setdefault((image.product_id, image.colour), image)
    found = {
        row.id: of_colour.get((row.product_id, colours[row.id])) or first.get(row.product_id)
        for row in chosen
    }
    return {variant_id: image for variant_id, image in found.items() if image is not None}


def thumbnails_of_choices(db: Session, variant_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    return {
        key: public_url(thumb_key(image)) for key, image in _of_choices(db, variant_ids).items()
    }


def main_picture_of_choice(db: Session, variant_id: uuid.UUID) -> str | None:
    """Its address (a Telegram photo, D-113)."""
    image = _of_choices(db, [variant_id]).get(variant_id)
    return public_url(main_key(image)) if image is not None else None


def first_main_keys(db: Session, product_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """The same first picture at its main size: its name in the public store."""
    return {image.product_id: main_key(image) for image in _first(db, product_ids)}


def taken_down_thumbnails(
    db: Session, product_ids: list[uuid.UUID], viewer_user_id: uuid.UUID
) -> dict[uuid.UUID, str]:
    """The first photo of each listing whose public copies are out (D-137), for one
    member of staff or of its shop: links of five minutes, of their own."""
    return {
        image.product_id: taken_down_url(image, viewer_user_id)
        for image in _first(db, product_ids, public=False)
    }


def _first(db: Session, product_ids: list[uuid.UUID], *, public: bool = True) -> list[ProductImage]:
    if not product_ids:
        return []
    out = ProductImage.public_copies_removed_at
    first = (
        select(ProductImage)
        .where(
            ProductImage.product_id.in_(product_ids),
            ProductImage.kind == ImageKind.CATALOGUE,
            ProductImage.status == ImageStatus.READY,
            out.is_(None) if public else out.is_not(None),
        )
        .order_by(
            ProductImage.product_id,
            ProductImage.position,
            ProductImage.created_at,
            ProductImage.id,
        )
        .ext(distinct_on(ProductImage.product_id))
    )
    return list(db.scalars(first))


def _row(image: ProductImage, viewer_user_id: uuid.UUID | None = None) -> dict[str, Any]:
    return {
        "id": image.id,
        "product_id": image.product_id,
        "kind": image.kind,
        "seller_id": image.seller_id,
        "status": image.status,
        "position": image.position,
        "width": image.width,
        "height": image.height,
        "thumb_bytes": image.thumb_bytes,
        "main_bytes": image.main_bytes,
        "failure_reason": image.failure_reason,
        "removed_reason": image.removed_reason,
        "created_at": image.created_at,
        **_urls(image, viewer_user_id),
    }


def staff_images(
    db: Session, product_id: uuid.UUID, viewer_user_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Every picture of a product, in every state, for moderation (AD-03)."""
    if db.get(Product, product_id) is None:
        raise NotFound("product_not_found", "That product was not found.")
    return [
        _row(image, viewer_user_id)
        for image in db.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == product_id)
            .order_by(ProductImage.kind, ProductImage.position, ProductImage.created_at)
        )
    ]


def seller_images(
    db: Session, seller_id: uuid.UUID, product_id: uuid.UUID, viewer_user_id: uuid.UUID
) -> list[dict[str, Any]]:
    """A seller's own photos of one product, in every state. Never another
    seller's photos, and never the catalogue's."""
    return [
        _row(image, viewer_user_id)
        for image in db.scalars(
            select(ProductImage)
            .where(ProductImage.product_id == product_id, ProductImage.seller_id == seller_id)
            .order_by(ProductImage.created_at, ProductImage.id)
        )
    ]


def one(image: ProductImage, viewer_user_id: uuid.UUID | None = None) -> dict[str, Any]:
    return _row(image, viewer_user_id)
