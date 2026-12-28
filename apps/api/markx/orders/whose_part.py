"""Whose part of an order a message is about (D-181).

An order from two shops has two parts, and each goes its own way: one is at the door while the other
is on a bus for days. A message about one of them names its shop, or "your order was delivered" would
be said of goods that are still on their way.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection, Mapping
from typing import Any

from sqlalchemy import exists, select
from sqlalchemy.orm import Session, aliased

from markx.orders.models import SellerOrder
from markx.sellers.models import Store


def shops(db: Session, seller_order_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, str]:
    """The name of each part's shop, only where the order has a part of another shop too."""
    if not seller_order_ids:
        return {}
    other = aliased(SellerOrder)
    rows = db.execute(
        select(SellerOrder.id, Store.name)
        .join(Store, Store.seller_id == SellerOrder.seller_id)
        .where(
            SellerOrder.id.in_(seller_order_ids),
            exists(
                select(other.id).where(
                    other.order_id == SellerOrder.order_id, other.id != SellerOrder.id
                )
            ),
        )
    )
    return {part: " ".join(name.split()) for part, name in rows}


def part_in(template: str, params: Mapping[str, Any]) -> uuid.UUID | None:
    """The part that a message to a buyer is about; None for a shop's and for any other message."""
    if not template.startswith(("order.", "dispute.")) or "seller_id" in params:
        return None
    try:
        return uuid.UUID(str(params["seller_order_id"]))
    except (KeyError, ValueError):
        return None


def shop_of(db: Session, template: str, params: Mapping[str, Any]) -> str | None:
    part = part_in(template, params)
    return shops(db, [part]).get(part) if part is not None else None
