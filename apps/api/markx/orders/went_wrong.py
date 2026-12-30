"""How often a shop's goods were wrong (D-189): the delivered orders that ended with all of the money
back, with a part of it, or with another piece.

A problem can be reported only on a delivered part, and a part has at most one (D-176): so each order
of a shop counts once. It counts from the moment the problem has ended, whether shop and buyer agreed
or staff decided; one that ended with "no action" does not, and one that is still open not yet.

Staff call a shop whose goods are often wrong ("Shops to call"): of the orders that were handed over in
the last 30 days at least three ended so, and more than one in five.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import aggregate_order_by
from sqlalchemy.orm import Session

from markx.orders.models import SellerOrder
from markx.sellers.models import Seller, SellerStatus
from markx.trust.models import CaseDecision, DisputeCase

# PROVISIONAL (P-189-2), named by the founder: when a shop's goods are often wrong. `DAYS` counts the
# orders by the moment they were handed over (`delivered_at`), the bad ones and all of them alike, so
# that both numbers are of the same orders. At least `AT_LEAST` of them ended badly, and more than one
# in `ONE_IN`: exactly one in five is not yet often.
DAYS = 30
AT_LEAST = 3
ONE_IN = 5

_BAD = (CaseDecision.SELLER_REFUNDED, CaseDecision.PART_BACK, CaseDecision.ANOTHER_PIECE)


@dataclass(frozen=True, slots=True)
class Ends:
    """How many of a shop's orders ended with all of the money back, with a part of it and with
    another piece, and how much was given back in all."""

    delivered: int
    all_back: int
    part_back: int
    another_piece: int
    given_back_santim: int


def _counts() -> tuple[Any, ...]:
    ended = [
        func.count().filter(DisputeCase.decision == one).label(name)
        for one, name in zip(_BAD, ("all_back", "part_back", "another_piece"), strict=True)
    ]
    return (
        func.count().label("delivered"),
        *ended,
        func.coalesce(func.sum(SellerOrder.given_back_santim), 0).label("given_back_santim"),
    )


def of_shop(db: Session, seller_id: uuid.UUID) -> Ends:
    """Of all time: for the staff's page of a shop."""
    row = db.execute(
        select(*_counts())
        .select_from(SellerOrder)
        .outerjoin(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
        .where(SellerOrder.seller_id == seller_id, SellerOrder.delivered_at.is_not(None))
    ).one()
    return Ends(*map(int, row))


def often_wrong(now: datetime) -> Any:
    """The shops whose goods are often wrong, with their numbers of the last 30 days. `since`: when
    the third of these orders ended so. Only shops that sell: there is nothing to call one for that
    staff have stopped, or that is closed."""
    bad = DisputeCase.decision.in_(_BAD)
    ends = func.array_agg(
        aggregate_order_by(DisputeCase.resolved_at, DisputeCase.resolved_at.asc())
    ).filter(bad)
    how_many = func.count().filter(bad)
    return (
        select(SellerOrder.seller_id, *_counts(), ends[AT_LEAST].label("since"))
        .join(Seller, Seller.id == SellerOrder.seller_id)
        .outerjoin(DisputeCase, DisputeCase.seller_order_id == SellerOrder.id)
        .where(
            Seller.status == SellerStatus.ACTIVE,
            SellerOrder.delivered_at > now - timedelta(days=DAYS),
            SellerOrder.delivered_at <= now,
        )
        .group_by(SellerOrder.seller_id)
        .having(how_many >= AT_LEAST, how_many * ONE_IN > func.count())
    )
