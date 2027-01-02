"""Reading reviews and rating totals (blueprint D.15, D.1, AD-12; D-066).

The public sees published reviews only, without the buyer's name or phone:
"a verified buyer", the product's variant, the store and the month. Totals
come from `rating_summaries`.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.catalog import visibility
from markx.catalog.models import Product
from markx.catalog.selectors import resolve_merged
from markx.core import settings_store
from markx.core.errors import NotFound
from markx.images.selectors import thumbnails_of_choices
from markx.orders.models import Order, OrderItem, SellerOrder, SellerOrderStatus
from markx.saying_no import hidden
from markx.sellers.models import Store
from markx.sellers.selectors import named_stores, public_store
from markx.trust.models import RatingSummary, Review, ReviewStatus


def summary(db: Session, subject_type: str, subject_ids: Sequence[uuid.UUID]) -> dict[str, Any]:
    """Count, average to two places, and how many gave each star."""
    rows = list(
        db.scalars(
            select(RatingSummary).where(
                RatingSummary.subject_type == subject_type,
                RatingSummary.subject_id.in_(list(subject_ids)),
            )
        )
    )
    count = sum(r.review_count for r in rows)
    total = sum(r.rating_sum for r in rows)
    stars = {str(star): sum(getattr(r, f"count_{star}") for r in rows) for star in range(1, 6)}
    return {
        "count": count,
        "average": round(total / count, 2) if count else None,
        "stars": stars,
    }


def card_ratings(
    db: Session, product_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[float, int]]:
    """Each rated product's average, to two places, and how many reviews, for
    the product cards (D-123): the same totals its own page shows, with the
    reviews of the products merged into it. An unrated product is left out."""
    if not product_ids:
        return {}
    family = (
        select(Product.id.label("shown"), Product.id.label("member"))
        .where(Product.id.in_(list(product_ids)))
        .cte("family", recursive=True)
    )
    family = family.union_all(
        select(family.c.shown, Product.id).where(Product.merged_into_id == family.c.member)
    )
    rows = db.execute(
        select(
            family.c.shown,
            func.sum(RatingSummary.rating_sum),
            func.sum(RatingSummary.review_count),
        )
        .join(
            RatingSummary,
            and_(
                RatingSummary.subject_type == "product",
                RatingSummary.subject_id == family.c.member,
            ),
        )
        .group_by(family.c.shown)
    ).all()
    return {
        product_id: (round(int(total) / int(count), 2), int(count))
        for product_id, total, count in rows
        if count
    }


def shop_ratings(
    db: Session, seller_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, tuple[float, int]]:
    """Each rated shop's average, to two places, and how many reviews, as its own page shows
    them, to stand beside its offer (D-179). An unrated shop is left out."""
    if not seller_ids:
        return {}
    rows = db.execute(
        select(RatingSummary.subject_id, RatingSummary.rating_sum, RatingSummary.review_count)
        .where(
            RatingSummary.subject_type == "seller",
            RatingSummary.subject_id.in_(list(seller_ids)),
            RatingSummary.review_count > 0,
        )
    ).all()  # fmt: skip
    return {
        seller_id: (round(int(total) / int(count), 2), int(count))
        for seller_id, total, count in rows
    }


def _rows(db: Session, query: Any, language: str) -> list[dict[str, Any]]:
    out = []
    gone = hidden.seen(db).shops
    for review, item, store_slug in db.execute(query).all():
        out.append(
            {
                "id": review.id,
                "product_rating": review.product_rating,
                "seller_rating": review.seller_rating,
                "body": review.body,
                "variant_label": item.variant_label_am
                if language == "am"
                else item.variant_label_en,
                "store_slug": store_slug,
                "created_at": review.created_at,
                # What a hidden shop says is gone with it (D-216).
                "seller_reply": None if review.seller_id in gone else review.seller_reply,
                "seller_replied_at": None if review.seller_id in gone else review.seller_replied_at,
            }
        )
    return out


def _published(db: Session, subject_condition: Any, before: uuid.UUID | None, limit: int) -> Any:
    query = (
        select(Review, OrderItem, Store.slug)
        .join(OrderItem, OrderItem.id == Review.order_item_id)
        .join(Store, Store.seller_id == Review.seller_id)
        .where(
            subject_condition,
            Review.moderation_status == ReviewStatus.PUBLISHED,
            hidden.readable(db, Review.buyer_user_id),
            Review.id.not_in(hidden.seen(db).reviews),
        )
        .order_by(Review.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(Review.id < before)
    return query


def product_reviews(
    db: Session, slug: str, *, language: str, before: uuid.UUID | None, limit: int
) -> dict[str, Any]:
    """A product page's reviews, newest first. A product merged into another
    shows on the survivor's page, with its reviews and totals."""
    not_found = NotFound("product_not_found", "That product was not found.")
    product = db.scalar(select(Product).where(Product.slug == slug))
    if product is None:
        raise not_found
    survivor = resolve_merged(db, product)
    if not visibility.is_shown(db, survivor):  # approved, with a ready photo (D-113)
        raise not_found
    family = select(Product.id).where(Product.id == survivor.id).cte("family", recursive=True)
    family = family.union_all(select(Product.id).where(Product.merged_into_id == family.c.id))
    ids = list(db.scalars(select(family.c.id)))
    rows = _rows(db, _published(db, Review.product_id.in_(ids), before, limit), language)
    return {
        "product_slug": survivor.slug,
        "summary": summary(db, "product", ids),
        "reviews": rows,
        "stores": named_stores(db, {row["store_slug"] for row in rows}),
    }


def store_reviews(
    db: Session, slug: str, *, language: str, before: uuid.UUID | None, limit: int
) -> dict[str, Any]:
    """A store's reviews (the seller rating), only for a store that trades."""
    found = public_store(db, slug)
    if found is None:
        raise NotFound("store_not_found", "That store was not found.")
    seller, store = found
    return {
        "store_slug": store.slug,
        "summary": summary(db, "seller", [seller.id]),
        "reviews": _rows(
            db, _published(db, Review.seller_id == seller.id, before, limit), language
        ),
    }


Viewer = Literal["buyer", "seller", "staff"]


def _private_row(
    review: Review,
    item: OrderItem,
    order: Order,
    store: str,
    seller_order: SellerOrder,
    language: str,
    *,
    viewer: Viewer,
    window: timedelta,
    now: datetime,
) -> dict[str, Any]:
    """A review as `viewer` sees it, with what that viewer may do with it now,
    by the same rules the service applies (the web app shows a form only when
    it is allowed; the service checks again)."""
    open_until = (
        seller_order.completed_at + window
        if seller_order.status == SellerOrderStatus.COMPLETED and seller_order.completed_at
        else None
    )
    row = {
        "id": review.id,
        "order_id": order.id,
        "order_code": order.code,
        "order_item_id": item.id,
        "product_id": review.product_id,
        "title": item.title_am if language == "am" else item.title_en,
        "variant_label": item.variant_label_am if language == "am" else item.variant_label_en,
        "store_slug": store,
        "product_rating": review.product_rating,
        "seller_rating": review.seller_rating,
        "body": review.body,
        "status": review.moderation_status,
        "held_reason": review.held_reason,
        "moderation_reason": review.moderation_reason,
        "seller_reply": review.seller_reply,
        "seller_replied_at": review.seller_replied_at,
        "created_at": review.created_at,
        "updated_at": review.updated_at,
        "can_edit": viewer == "buyer"
        and review.moderation_status != ReviewStatus.HIDDEN
        and review.seller_reply is None
        and open_until is not None
        and now < open_until,
        "can_reply": viewer == "seller" and review.moderation_status == ReviewStatus.PUBLISHED,
    }
    if viewer == "buyer":
        # Only that it is being checked (D-134); staff see why.
        row.update(held_reason=None)
    if viewer == "seller":
        # The store never learns which order, and so which buyer, wrote it:
        # its order pages show each line's id beside the buyer's contact
        # (D-086). "Verified purchase" is the review's existence, not a link.
        row.update(order_code=None, order_id=None, order_item_id=None, held_reason=None)
    return row


def _rows_for(db: Session, query: Any, language: str, viewer: Viewer) -> list[dict[str, Any]]:
    window = _window(db)
    now = datetime.now(UTC)
    return [
        _private_row(r, i, o, s, so, language, viewer=viewer, window=window, now=now)
        for r, i, o, s, so in db.execute(query).all()
    ]


def _window(db: Session) -> timedelta:
    return timedelta(days=settings_store.get_int(db, "reviews.window_days"))


def _private_query(condition: Any, before: uuid.UUID | None, limit: int) -> Any:
    query = (
        select(Review, OrderItem, Order, Store.slug, SellerOrder)
        .join(OrderItem, OrderItem.id == Review.order_item_id)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == Review.seller_id)
        .where(condition)
        .order_by(Review.id.desc())
        .limit(limit)
    )
    if before is not None:
        query = query.where(Review.id < before)
    return query


def one_review(
    db: Session, review_id: uuid.UUID, *, language: str, viewer: Viewer
) -> dict[str, Any]:
    """One review as its buyer, its store (without the order code) or staff see it."""
    rows = _rows_for(db, _private_query(Review.id == review_id, None, 1), language, viewer)
    if not rows:
        raise NotFound("review_not_found", "That review was not found.")
    return rows[0]


def buyer_reviews(
    db: Session, user: User, *, language: str, limit: int = 100
) -> list[dict[str, Any]]:
    """The buyer's own reviews in every state, with what staff decided."""
    return _rows_for(
        db, _private_query(Review.buyer_user_id == user.id, None, limit), language, "buyer"
    )


def seller_reviews(
    db: Session, seller_id: uuid.UUID, *, language: str, before: uuid.UUID | None, limit: int
) -> list[dict[str, Any]]:
    """Reviews of this store that buyers can see or that staff hid. A held
    review is the staff's to decide first, so the seller does not see it
    yet. The buyer's name and order code are not shown to the seller."""
    condition = (Review.seller_id == seller_id) & (Review.moderation_status != ReviewStatus.HELD)
    return _rows_for(db, _private_query(condition, before, limit), language, "seller")


def staff_reviews(
    db: Session, *, status: str | None, language: str, before: uuid.UUID | None, limit: int
) -> list[dict[str, Any]]:
    """The moderation queue (AD-12): held reviews first by default."""
    condition = Review.moderation_status == (status or ReviewStatus.HELD)
    return _rows_for(db, _private_query(condition, before, limit), language, "staff")


def reviewable_items(db: Session, user: User, *, language: str) -> list[dict[str, Any]]:
    """Items of the buyer's completed orders not reviewed yet, while the
    window is open: what "rate this purchase" offers."""
    window = _window(db)
    rows = db.execute(
        select(OrderItem, Order, SellerOrder, Store.slug)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .join(Order, Order.id == SellerOrder.order_id)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .outerjoin(Review, Review.order_item_id == OrderItem.id)
        .where(
            Order.buyer_user_id == user.id,
            SellerOrder.status == SellerOrderStatus.COMPLETED,
            SellerOrder.completed_at > func.now() - window,
            Review.id.is_(None),
        )
        .order_by(SellerOrder.completed_at.desc(), OrderItem.id)
    ).all()
    thumbs = thumbnails_of_choices(db, [item.variant_id for item, *_ in rows])
    return [
        {
            "order_id": order.id,
            "order_code": order.code,
            "order_item_id": item.id,
            "product_id": item.product_id,
            "thumb_url": thumbs.get(item.variant_id),
            "title": item.title_am if language == "am" else item.title_en,
            "variant_label": item.variant_label_am if language == "am" else item.variant_label_en,
            "store_slug": store,
            "review_until": seller_order.completed_at + window,
        }
        for item, order, seller_order, store in rows
        if seller_order.completed_at is not None
    ]
