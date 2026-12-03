"""Which products a buyer sees: one rule, used everywhere (D-113).

The founder's decision: **a buyer must always see a photo.** So a product is
shown to buyers only when it is approved **and** has at least one catalogue
picture that is ready (rendered by the worker; D-062). Every buyer-facing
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
from typing import Any

from sqlalchemy import ColumnElement, and_, exists, func, select
from sqlalchemy.orm import Session

from markx.catalog.models import ImageKind, ImageStatus, Product, ProductImage, ProductStatus

# A picture that counts for approval: uploaded and not failed or removed.
APPROVABLE_PHOTO_STATUSES = (ImageStatus.PROCESSING.value, ImageStatus.READY.value)


def has_ready_photo(product_id: Any = Product.id) -> ColumnElement[bool]:
    """True where the product has a ready catalogue picture (a buyer sees it)."""
    return exists().where(
        ProductImage.product_id == product_id,
        ProductImage.kind == ImageKind.CATALOGUE.value,
        ProductImage.status == ImageStatus.READY.value,
    )


def shown_to_buyers() -> ColumnElement[bool]:
    """The SQL condition for "a buyer may see this product" (on `Product`)."""
    return and_(Product.status == ProductStatus.APPROVED.value, has_ready_photo(Product.id))


def is_shown(db: Session, product: Product) -> bool:
    """The same rule for one product already loaded."""
    if product.status != ProductStatus.APPROVED:
        return False
    return bool(db.scalar(select(has_ready_photo(product.id))))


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
