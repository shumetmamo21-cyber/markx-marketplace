"""How much an order is of: pieces, pairs, kilos and so on, each by themselves (D-215). They are never added
up: twelve kilos of coffee and three cups are not fifteen of anything."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.orders.models import OrderItem


def how_much(
    db: Session, seller_order_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[int, str]]]:
    """How much was ordered of each shop's part (D-211), pieces and kilos each by themselves (D-215)."""
    found: dict[uuid.UUID, list[tuple[int, str]]] = {}
    for part, unit, many in db.execute(
        select(OrderItem.seller_order_id, OrderItem.unit, func.sum(OrderItem.quantity))
        .where(OrderItem.seller_order_id.in_(list(seller_order_ids)))
        .group_by(OrderItem.seller_order_id, OrderItem.unit)
    ):
        found.setdefault(part, []).append((int(many), unit))
    return found
