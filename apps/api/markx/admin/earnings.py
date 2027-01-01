"""What MarkX earns, in birr, for "Today" (D-206): this month and the one before, in Addis Ababa time.
Only for the super administrator. It reads what the bills are made of, and changes nothing."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from itertools import batched

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.billing import service as billing
from markx.billing.models import BillStatus, SellerBill
from markx.orders import service as orders
from markx.orders.models import OrderItem, SellerOrder
from markx.payments.models import FeeCharge

# So many sales are asked about in one question to the database.
AT_ONCE = 1_000


@dataclass(frozen=True, slots=True)
class Month:
    month: date
    # Completed sales whose fee was not taken back: the goods alone, as the fee is counted (J.8).
    sales: int
    sales_santim: int
    # The fee on all of them, as each line has its rate and its ceiling; and how much of it nobody
    # pays, because the sale fell into its shop's founding months.
    fee_santim: int
    free_santim: int
    # The bills for this month that were sent, and what came for them until now. A month is billed
    # after it has ended.
    billed_santim: int
    paid_santim: int


def _fee_of_the_free(db: Session, parts: list[SellerOrder]) -> int:
    """What the sales that were free would have cost: reckoned as the fee itself is, from the rate and the
    ceiling that each line got when it was ordered."""
    lines: dict[uuid.UUID, list[OrderItem]] = defaultdict(list)
    for some in batched(parts, AT_ONCE, strict=False):
        for item in db.scalars(
            select(OrderItem)
            .where(OrderItem.seller_order_id.in_([part.id for part in some]))
            .order_by(OrderItem.id)
        ):
            lines[item.seller_order_id].append(item)
    return sum(orders.fee_as_ordered(db, part, lines[part.id]).amount.amount for part in parts)


def of_month(db: Session, month: date) -> Month:
    start, end = billing.month_bounds(month)
    this_month = (
        SellerOrder.id == FeeCharge.seller_order_id,
        billing._sold_at() >= start, billing._sold_at() < end, FeeCharge.reversed_at.is_(None),
    )  # fmt: skip
    sales, value, paying = db.execute(
        select(
            func.count(), func.coalesce(func.sum(FeeCharge.item_value_santim), 0),
            func.coalesce(func.sum(FeeCharge.amount_santim), 0),
        ).where(*this_month)
    ).one()  # fmt: skip
    free = _fee_of_the_free(
        db,
        list(
            db.scalars(
                select(SellerOrder).join(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
                .where(*this_month, FeeCharge.free_rule_id.is_not(None))
            )
        ),
    )  # fmt: skip
    # One below zero is a credit for the next, and nobody pays it.
    billed, paid = db.execute(
        select(
            func.coalesce(func.sum(SellerBill.total_santim), 0),
            func.coalesce(func.sum(SellerBill.came_santim), 0),
        ).where(
            SellerBill.month == month, SellerBill.status != BillStatus.DRAFT,
            SellerBill.total_santim > 0,
        )
    ).one()  # fmt: skip
    return Month(
        month=month, sales=int(sales), sales_santim=int(value), fee_santim=int(paying) + free,
        free_santim=free, billed_santim=int(billed), paid_santim=int(paid),
    )  # fmt: skip


def both(db: Session, now: datetime) -> list[Month]:
    month = billing.month_of(now)
    return [of_month(db, month), of_month(db, billing.previous_month(month))]
