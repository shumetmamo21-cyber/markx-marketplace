"""The first goal, in three numbers (D-148; the blueprint, Part One, section 7.1, marks 11
and 12): how far MarkX is, for the super administrator. Only numbers; nothing depends on
them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from markx.admin import service
from markx.catalog.models import ProductVariant
from markx.offers.models import Inventory, Offer
from markx.orders.models import SellerOrder, SellerOrderStatus
from markx.sellers.models import Seller, SellerStatus

# PROVISIONAL (P-148-1), the founder's own marks. This is their one place.
ACTIVE_SHOPS = 30
PRODUCTS_ON_SALE = 500
ORDERS_DELIVERED_AND_PAID = 50


@dataclass(frozen=True, slots=True)
class Mark:
    have: int
    of: int


@dataclass(frozen=True, slots=True)
class FirstGoal:
    shops: Mark
    products: Mark
    orders: Mark


def orders_delivered_and_paid() -> Select[uuid.UUID]:
    """The orders that count for the third number, each once."""
    return (
        select(SellerOrder.order_id)
        .where(
            SellerOrder.status.in_((SellerOrderStatus.DELIVERED, SellerOrderStatus.COMPLETED)),
            SellerOrder.paid_at.is_not(None),
        )
        .distinct()
    )


def first_goal(db: Session) -> FirstGoal:
    """PROVISIONAL (P-148-2), what counts: a shop that is approved and neither suspended nor
    closed, also one whose orders pause for a bill; a shop's product that a buyer can see
    with a photo and order now, once however many versions it has (the same one in two shops
    is two); an order of which something was handed over and is paid, by what
    the shop recorded, was not given back, and has no open problem."""

    def count(query: object) -> int:
        return int(db.scalar(select(func.count()).select_from(query)) or 0)  # type: ignore[arg-type]

    # Pieces are left, or none are counted: made to order, or digital.
    products = (
        service.on_sale(db)
        .join(Inventory, Inventory.offer_id == Offer.id)
        .where(
            or_(
                Inventory.on_hand > Inventory.reserved,
                Offer.made_to_order_days.is_not(None),
                Offer.digital_delivery.is_not(None),
            )
        )
        .with_only_columns(Offer.seller_id, ProductVariant.product_id)
        # The same as `distinct()`, without putting them all in order first (D-193).
        .group_by(Offer.seller_id, ProductVariant.product_id)
    )
    shops = select(Seller.id).where(Seller.status == SellerStatus.ACTIVE)
    orders = orders_delivered_and_paid()
    return FirstGoal(
        shops=Mark(count(shops.subquery()), ACTIVE_SHOPS),
        products=Mark(count(products.subquery()), PRODUCTS_ON_SALE),
        orders=Mark(count(orders.subquery()), ORDERS_DELIVERED_AND_PAID),
    )
