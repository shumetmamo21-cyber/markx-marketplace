"""What is in the shop now (D-185): the number that a shop reads and types.

`inventory.on_hand` and `reserved` are MarkX's own book: a piece stays in both from the order until it
completes, comes back or ends, so that what is free to sell is always their difference. A shopkeeper
counts a shelf. So each piece that is held belongs to one of three places:

* **kept in the shop:** ordered, accepted or packed, or another piece in place of a wrong one that has
  not been sent yet;
* **on the way:** with a rider or a bus, or after a delivery that did not work, until the shop says that
  the goods are back on the shelf (PROVISIONAL P-185-1: what is on the way is not in the shop);
* **with the buyer:** handed over, while a problem can still be reported or is being settled.

In the shop = the book's number without the last two = kept for orders + free to sell. What is typed
is that number, and `offers.service` adds the pieces that are away (`away`), read while the row of the
stock is held: whoever hands an order over in the same moment waits for it, or is waited for.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from typing import Any

from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.orm import Session

from markx.offers.models import InventoryReservation, ReservationStatus

ORDERS_NAMED = 20


@dataclass(frozen=True, slots=True)
class Away:
    """The pieces of one offer that are held and not in the shop."""

    on_the_way: int = 0
    with_buyers: int = 0

    @property
    def pieces(self) -> int:
        return self.on_the_way + self.with_buyers


NOTHING = Away()


def _places() -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    """Of a held piece, joined to its order and to the problem with it: on the way, or with the buyer."""
    from markx.orders.models import SellerOrder
    from markx.orders.models import SellerOrderStatus as S
    from markx.trust.models import CaseStage, DisputeCase, StaffWhy

    first = ~InventoryReservation.replacement
    on_the_way = and_(first, SellerOrder.status.in_((S.OUT_FOR_DELIVERY, S.DELIVERY_FAILED)))
    with_buyer = or_(
        and_(first, SellerOrder.status.in_((S.DELIVERED, S.DISPUTED))),
        # The shop has said that the other piece is there (D-176), and nobody has decided since that it
        # has still to send one.
        and_(
            InventoryReservation.replacement,
            or_(
                DisputeCase.stage == CaseStage.CHECK,
                and_(
                    DisputeCase.stage == CaseStage.STAFF,
                    DisputeCase.staff_why == StaffWhy.BUYER_SAYS_NOT,
                ),
            ),
        ),
    )
    return on_the_way, with_buyer


def _held(*columns: Any) -> Any:
    from markx.orders.models import OrderItem, SellerOrder
    from markx.trust.models import DisputeCase

    return (
        select(*columns)
        .select_from(InventoryReservation)
        .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
        .join(SellerOrder, SellerOrder.id == OrderItem.seller_order_id)
        .outerjoin(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
        .where(InventoryReservation.status == ReservationStatus.HELD)
    )


def away(db: Session, offer_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, Away]:
    """For each of these offers that has some; the others have none."""
    if not offer_ids:
        return {}
    on_the_way, with_buyer = _places()
    pieces = InventoryReservation.quantity
    rows = db.execute(
        _held(
            InventoryReservation.offer_id,
            func.coalesce(func.sum(pieces).filter(on_the_way), 0),
            func.coalesce(func.sum(pieces).filter(with_buyer), 0),
        )
        .where(InventoryReservation.offer_id.in_(offer_ids))
        .group_by(InventoryReservation.offer_id)
    )
    return {offer_id: Away(int(road), int(there)) for offer_id, road, there in rows}


def kept_for(db: Session, offer_id: uuid.UUID) -> list[dict[str, Any]]:
    """The orders for which pieces of this offer are kept in the shop, the oldest first: each with
    how many."""
    from markx.orders.models import Order, SellerOrder

    on_the_way, with_buyer = _places()
    rows = db.execute(
        _held(SellerOrder.id, Order.code, func.sum(InventoryReservation.quantity))
        .join(Order, Order.id == SellerOrder.order_id)
        .where(
            # Not what the line bought: another size may be kept in its place (D-209, D-214).
            InventoryReservation.offer_id == offer_id,
            ~func.coalesce(on_the_way, False),
            ~func.coalesce(with_buyer, False),
        )
        .group_by(SellerOrder.id, Order.code)
        .order_by(SellerOrder.id)
        .limit(ORDERS_NAMED)
    )
    return [
        {"seller_order_id": str(part), "order_code": code, "pieces": int(pieces)}
        for part, code, pieces in rows
    ]
