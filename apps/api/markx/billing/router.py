"""MarkX's fee and the shops' monthly bills (D-116).

Staff (blueprint C.4):
`GET  /admin/fees/rules`                              every fee rule ("change fees")
`POST /admin/fees/rules`                              a new version of the rule
`POST /admin/seller-orders/{id}/fee-reversal`         take back a sale's fee ("approve money")
`GET  /admin/bills?status=&month=`                    the bills ("approve money")
`GET  /admin/bills/{bill_id}`                         one bill, line by line
`POST /admin/bills/{bill_id}/send`                    a draft goes to the shop
`POST /admin/bills/{bill_id}/paid`                    the shop paid MarkX

A shop (C.3 "see statements": the owner and finance):
`GET  /seller/{seller_id}/bills`                      its sent and paid bills
`GET  /seller/{seller_id}/bills/{bill_id}`            one, line by line
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field

from markx.accounts.deps import Principal, SellerContext, require_seller, require_staff
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.billing import service
from markx.core.http import Db
from markx.core.schemas import ApiModel

admin_router = APIRouter(prefix="/admin", tags=["admin: fees and bills"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: bills"])

FeeChanger = Annotated[Principal, Depends(require_staff(StaffCapability.CHANGE_FEES))]
MoneyApprover = Annotated[Principal, Depends(require_staff(StaffCapability.APPROVE_MONEY))]
StatementReader = Annotated[SellerContext, Depends(require_seller(SellerCapability.SEE_STATEMENTS))]


class FeeRuleOut(ApiModel):
    id: uuid.UUID
    scope: str
    payment_kind: str
    rate_bps: int
    cap_santim: int | None
    valid_from: datetime
    valid_to: datetime | None
    created_at: datetime
    in_force: bool
    upcoming: bool
    # D-117: a founding shop's free months (scope `founding`) name the shop;
    # null for a rule that is not one shop's.
    seller_id: uuid.UUID | None = None
    shop_name: str | None = None


class FeeRulesOut(ApiModel):
    rules: list[FeeRuleOut]


class FeeRuleIn(ApiModel):
    """Basis points (300 is 3%); the cap in santim per shop's part of an
    order, or null for none; the start with its time zone, or null for now."""

    rate_bps: int = Field(ge=0, le=service.MAX_RATE_BPS)
    cap_santim: int | None = Field(default=None, gt=0, le=service.MAX_CAP_SANTIM)
    valid_from: datetime | None = None


class FeeReversalIn(ApiModel):
    reason: Literal["refunded", "returned"]
    note: str = Field(min_length=3, max_length=service.NOTE_MAX_CHARS)


class FeeReversalOut(ApiModel):
    seller_order_id: uuid.UUID
    amount_santim: int
    reversed_at: datetime
    reason: str


class BillLineOut(ApiModel):
    kind: Literal["fee", "reversal", "credit"]
    seller_order_id: uuid.UUID | None
    order_code: str | None
    from_month: date | None
    happened_at: datetime
    item_value_santim: int
    amount_santim: int
    # D-117: a sale completed in the shop's free founding months, at 0.
    free: bool = False


class BillOut(ApiModel):
    id: uuid.UUID
    seller_id: uuid.UUID
    shop_name: str
    month: date
    status: Literal["draft", "sent", "paid"]
    sales_santim: int
    fees_santim: int
    reversals_santim: int
    credit_santim: int
    total_santim: int
    created_at: datetime
    sent_at: datetime | None
    due_at: datetime | None
    reminded_at: datetime | None
    paused_at: datetime | None
    paid_at: datetime | None
    paid_method: str | None
    paid_reference: str | None
    # D-117: how many sales on the bill were free in the shop's founding
    # months, and the moment those months end (null when there are none).
    free_sales: int = 0
    free_until: datetime | None = None
    lines: list[BillLineOut]


class PaymentTermsOut(ApiModel):
    # MarkX's telebirr number or bank account, or null until the founder fills it in.
    payment_details: str | None
    # A sent bill is due this many days later; this many days after its due
    # day, still unpaid, the shop's new orders pause (PROVISIONAL P-116-4).
    due_days: int
    pause_after_days: int


class BillsOut(PaymentTermsOut):
    bills: list[BillOut]


class OwedBillsOut(BillsOut):
    """What the shops of one person still have to pay MarkX (D-131)."""

    # What MarkX owes them for fees taken back: set against the bills.
    credit_santim: int


class ShopBillsOut(BillsOut):
    # Set while an unpaid bill pauses the shop's new orders.
    orders_paused_since: datetime | None
    # D-117: for a founding shop, the moment its free months end (or ended):
    # no fee on sales completed before it.
    founding_free_until: datetime | None = None


class BillDetailOut(PaymentTermsOut):
    bill: BillOut


class BillPaidIn(ApiModel):
    method: Literal["telebirr", "bank_transfer"]
    reference: str | None = Field(default=None, max_length=service.REFERENCE_MAX_CHARS)


def _now() -> datetime:
    return datetime.now(UTC)


# -- staff -----------------------------------------------------------------------


@admin_router.get("/fees/rules", response_model=FeeRulesOut)
def fee_rules(staff: FeeChanger, db: Db) -> FeeRulesOut:
    """Every rule, newest first: the one in force now, and any still to come;
    each founding shop's free months, by shop (D-117)."""
    return FeeRulesOut.model_validate({"rules": service.list_rules(db, _now())})


@admin_router.post("/fees/rules", response_model=FeeRuleOut, status_code=201)
def new_fee_rule(body: FeeRuleIn, staff: FeeChanger, request: Request, db: Db) -> FeeRuleOut:
    """A new version of the marketplace-wide rule. It applies to orders placed
    from its start on; a rule is never changed, and never starts in the past."""
    now = _now()
    rule = service.create_rule(
        db, staff.actor(request), rate_bps=body.rate_bps, cap_santim=body.cap_santim,
        valid_from=body.valid_from, now=now,
    )  # fmt: skip
    found = next(r for r in service.list_rules(db, now) if r["id"] == rule.id)
    return FeeRuleOut.model_validate(found)


@admin_router.post("/seller-orders/{seller_order_id}/fee-reversal", response_model=FeeReversalOut)
def reverse_fee(
    seller_order_id: uuid.UUID, body: FeeReversalIn, staff: MoneyApprover, request: Request, db: Db
) -> FeeReversalOut:
    """A completed sale the shop refunded or took back: its fee is taken back,
    in the ledger and on the shop's next bill."""
    charge = service.reverse_fee(
        db, staff.actor(request), seller_order_id, reason=body.reason, note=body.note, now=_now()
    )
    assert charge.reversed_at is not None
    assert charge.reversal_reason is not None
    return FeeReversalOut(
        seller_order_id=charge.seller_order_id, amount_santim=charge.amount_santim,
        reversed_at=charge.reversed_at, reason=charge.reversal_reason,
    )  # fmt: skip


@admin_router.get("/bills", response_model=BillsOut)
def bills(
    staff: MoneyApprover,
    db: Db,
    status: Annotated[Literal["draft", "sent", "paid"] | None, Query()] = None,
    month: Annotated[date | None, Query()] = None,
) -> BillsOut:
    """The newest months first; a draft waits for staff to review and send it."""
    return BillsOut.model_validate(
        {"bills": service.staff_bills(db, status=status, month=month), **service.payment_terms(db)}
    )


@admin_router.get("/bills/{bill_id}", response_model=BillDetailOut)
def bill(bill_id: uuid.UUID, staff: MoneyApprover, db: Db) -> BillDetailOut:
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id), **service.payment_terms(db)}
    )


@admin_router.post("/bills/{bill_id}/send", response_model=BillDetailOut)
def send_bill(bill_id: uuid.UUID, staff: MoneyApprover, request: Request, db: Db) -> BillDetailOut:
    """The shop sees the bill from now on, with its due day, and is told."""
    service.send_bill(db, staff.actor(request), bill_id, _now())
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id), **service.payment_terms(db)}
    )


@admin_router.post("/bills/{bill_id}/paid", response_model=BillDetailOut)
def bill_paid(
    bill_id: uuid.UUID, body: BillPaidIn, staff: MoneyApprover, request: Request, db: Db
) -> BillDetailOut:
    """The shop paid MarkX: recorded with the server's time, never from a
    screenshot alone. A pause on the shop's new orders is lifted."""
    service.mark_paid(
        db, staff.actor(request), bill_id, method=body.method, reference=body.reference,
        now=_now(),
    )  # fmt: skip
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id), **service.payment_terms(db)}
    )


# -- the shop --------------------------------------------------------------------


@seller_router.get("/bills", response_model=ShopBillsOut)
def my_bills(seller_id: uuid.UUID, context: StatementReader, db: Db) -> ShopBillsOut:
    """The shop's bills once sent, newest first, with where to pay MarkX and,
    for a founding shop, when its free months end."""
    return ShopBillsOut.model_validate(
        {
            "bills": service.shop_bills(db, context.seller.id),
            "orders_paused_since": context.seller.bill_paused_at,
            "founding_free_until": service.founding_free_until(db, context.seller.id),
            **service.payment_terms(db),
        }
    )


@seller_router.get("/bills/{bill_id}", response_model=BillDetailOut)
def my_bill(
    seller_id: uuid.UUID, bill_id: uuid.UUID, context: StatementReader, db: Db
) -> BillDetailOut:
    return BillDetailOut.model_validate(
        {"bill": service.shop_bill(db, context.seller.id, bill_id), **service.payment_terms(db)}
    )
