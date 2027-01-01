"""Performance routes (blueprint D.4, S-17, S-26; D-069; D-124).

`GET /seller/{seller_id}/performance?days=N`     the performance page (S-17)
`GET /seller/{seller_id}/weekly-reports`         past weekly messages (S-26)
`GET /seller/{seller_id}/summary`                what the seller centre opens with

Every member of the store may read them (C.3, "see performance"). The summary
gives each member only the parts their role may see on their own pages.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from markx.accounts.deps import SellerContext, require_seller
from markx.accounts.permissions import SellerCapability
from markx.core.http import Db
from markx.core.paging import more
from markx.performance import service
from markx.sellers.opening_schemas import OpeningOut

router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: performance"])
AnyMember = Annotated[SellerContext, Depends(require_seller())]
PerformanceReader = Annotated[
    SellerContext, Depends(require_seller(SellerCapability.SEE_PERFORMANCE))
]


class PerformanceOut(BaseModel):
    """Counts and shares (0 to 1, or null with nothing to divide); money in
    santim. "Received" counts the orders placed in the period; the moves
    (delivered, completed, problems) count what happened in it."""

    from_time: datetime
    to_time: datetime
    orders_received: int
    orders_confirmed: int
    orders_declined: int
    orders_unanswered: int
    # Cancelled by the buyer, and by the system because the store did not
    # fulfil the order before its hold ran out (D-043, D-086).
    orders_cancelled_by_buyer: int
    orders_cancelled_unfulfilled: int
    confirmation_share: float | None
    median_minutes_to_confirm: float | None
    delivered: int
    delivery_failed: int
    delivery_success_share: float | None
    completed: int
    completed_value_santim: int
    problems_reported: int
    problems_settled: int = Field(
        description="Problems that shop and buyer settled without MarkX's staff (D-176)."
    )
    refunded: int
    given_back_santim: int = Field(
        default=0, description="The money that the shop gave back to buyers, all or a part (D-211)."
    )
    new_reviews: int
    new_reviews_average: float | None
    rating_count: int
    rating_average: float | None
    active_offers: int
    prices_to_confirm: int
    low_stock_offers: int


class WeeklyReportOut(BaseModel):
    id: uuid.UUID
    week_start: date
    created_at: datetime
    figures: PerformanceOut


class SummaryAnswerOut(BaseModel):
    seller_order_id: uuid.UUID
    order_code: str
    answer_by: datetime


class SummaryProblemOut(BaseModel):
    seller_order_id: uuid.UUID
    order_code: str


class SummaryOrdersOut(BaseModel):
    # Problems buyers reported that wait for the shop's answer, and the one of
    # them that was reported first.
    problems: int
    problem_first: SummaryProblemOut | None
    # Placed and waiting for the shop's answer, and the one of them whose time
    # to answer runs out first.
    new: int
    answer_first: SummaryAnswerOut | None
    # Accepted and not packed yet.
    to_prepare: int


class SummarySalesOut(BaseModel):
    """The sales completed this month: the items' value, without delivery."""

    completed: int
    value_santim: int


class SummaryFeesOut(BaseModel):
    # MarkX's fee on this month's completed sales so far.
    month_santim: int
    # The bills already sent and not paid, what is left of them together, and the first due day.
    bills_to_pay: int
    to_pay_santim: int
    # Of these, how many the shop says it has paid, and staff have not looked yet (D-175).
    said_paid: int = 0
    due_at: datetime | None
    # Where staff gave that bill more time (D-189), its last day: only after it is it too late.
    time_given_until: date | None = None
    # For a founding shop, when its free months end or ended (D-117).
    founding_free_until: datetime | None


class SummaryPricesOut(BaseModel):
    """Products hidden, or hidden within three days, because nobody confirmed their
    prices for `limit_days` days (D-139)."""

    hidden: int
    soon: int
    # The first day, in Addis Ababa, on which one of `soon` is hidden.
    first_day: date | None
    limit_days: int


class SummaryOut(BaseModel):
    """Null for a part this member's role may not see (C.3)."""

    # The first day of the month, Addis Ababa time.
    month: date
    # Set while MarkX has paused the shop's new orders over an unpaid bill
    # (D-116). For every member: whoever waits for orders must know it.
    orders_paused_since: datetime | None
    orders: SummaryOrdersOut | None
    sales: SummarySalesOut | None
    fees: SummaryFeesOut | None
    # Also null while there is nothing to confirm.
    prices: SummaryPricesOut | None
    # For every member: whether the shop is open, and whether it is away (D-171). Null for a shop
    # that has not said its hours; `away_by` "markx" when orders passed without an answer.
    opening: OpeningOut | None = None
    away_by: Literal["shop", "markx"] | None = None
    # Questions of buyers that wait for an answer (D-172); null for a role that answers none.
    questions_waiting: int | None = None


@router.get("/performance", response_model=PerformanceOut)
def performance(
    context: PerformanceReader, db: Db, days: Annotated[int, Query(ge=1, le=90)] = 30
) -> PerformanceOut:
    """The last `days` days, up to now."""
    end = datetime.now(UTC)
    return PerformanceOut.model_validate(
        service.figures(db, context.seller.id, end - timedelta(days=days), end)
    )


@router.get("/summary", response_model=SummaryOut)
def summary(context: AnyMember, db: Db) -> SummaryOut:
    """The orders that wait for the shop, this month's sales, and MarkX's fees
    and bills."""
    return SummaryOut.model_validate(
        service.summary(db, context.seller, context.member.role, datetime.now(UTC))
    )


@router.get("/weekly-reports", response_model=list[WeeklyReportOut])
def weekly_reports(
    context: PerformanceReader, db: Db, limit: Annotated[int, more()] = 12
) -> list[WeeklyReportOut]:
    """Newest week first, exactly as each was sent."""
    return [
        WeeklyReportOut(
            id=r.id,
            week_start=r.week_start,
            created_at=r.created_at,
            figures=PerformanceOut.model_validate(r.figures),
        )
        for r in service.weekly_reports(db, context.seller.id, limit=limit)
    ]
