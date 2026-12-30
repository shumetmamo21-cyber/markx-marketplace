"""MarkX's fee and the shops' monthly bills (D-116).

Staff (blueprint C.4):
`GET  /admin/fees/rules`                              every fee rule ("change fees")
`POST /admin/fees/rules`                              a new version of the rule
`POST /admin/seller-orders/{id}/fee-reversal`         take back a sale's fee ("approve money")
`GET  /admin/bills?status=&month=&number=`            the bills ("approve money")
`GET  /admin/bills/{bill_id}`                         one bill, line by line
`POST /admin/bills/{bill_id}/send`                    a draft goes to the shop
`POST /admin/bills/{bill_id}/answer`                  what staff found of "I have paid" (D-175)
`POST /admin/bills/{bill_id}/paid`                    a payment that no shop announced
`POST /admin/bills/{bill_id}/more-time`               more time for one bill, until a day (D-189)

A shop (C.3 "see statements": the owner and finance):
`GET  /seller/{seller_id}/bills`                      its sent and paid bills
`GET  /seller/{seller_id}/bills/{bill_id}`            one, line by line
`POST /seller/{seller_id}/bills/{bill_id}/claim`      "I have paid" (D-175)
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import Field, StringConstraints

from markx.accounts.deps import Principal, SellerContext, require_seller, require_staff
from markx.accounts.permissions import SellerCapability, StaffCapability
from markx.billing import payments, service
from markx.core.http import Db
from markx.core.paging import more
from markx.core.schemas import ApiModel

admin_router = APIRouter(prefix="/admin", tags=["admin: fees and bills"])
seller_router = APIRouter(prefix="/seller/{seller_id}", tags=["seller: bills"])

FeeChanger = Annotated[Principal, Depends(require_staff(StaffCapability.CHANGE_FEES))]
# Whoever changes MarkX's fee has just shown who they are (D-190).
FeeMaker = Annotated[Principal, Depends(require_staff(StaffCapability.CHANGE_FEES, proved=True))]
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


class BillClaimOut(ApiModel):
    """ "I have paid", as the shop said it, and what staff found (D-175)."""

    id: uuid.UUID
    said_at: datetime
    paid_on: date
    method: Literal["telebirr", "bank_transfer"]
    amount_santim: int
    reference: str
    answer: Literal["all", "part", "nothing"] | None
    answered_at: datetime | None
    # What staff wrote to the shop.
    answer_words: str | None


class BillPaymentOut(ApiModel):
    """What came of a bill: a payment for it, or what was too much of an earlier one."""

    kind: Literal["paid", "carried"]
    at: datetime
    amount_santim: int
    # How much of it this bill needed, and how much was too much.
    for_bill_santim: int
    over_santim: int
    method: Literal["telebirr", "bank_transfer"] | None = None
    reference: str | None = None
    paid_on: date | None = None
    # Of what was carried over: the bill it was paid for.
    from_number: str | None = None
    from_month: date | None = None


class ReferenceCountedOut(ApiModel):
    """For staff: a payment with the same reference that is written down already."""

    number: str
    shop_name: str
    amount_santim: int
    at: datetime


class WentOnOut(ApiModel):
    """Off which later bill something came that was too much of a payment for this one."""

    amount_santim: int
    number: str
    month: date


class BillMoreTimeOut(ApiModel):
    """More time that staff gave for a bill (D-189): the last day, and what they wrote to the shop."""

    until: date
    words: str
    at: datetime


class BillOut(ApiModel):
    id: uuid.UUID
    number: str = Field(description="What the shop writes beside its payment.")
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
    # D-175: what came, what is left, every payment, and what the shop says.
    came_santim: int = 0
    left_santim: int = 0
    received_santim: int = Field(
        default=0, description="All that was paid for it, also what was too much."
    )
    stands: str = Field(description='How the bill stands: goes back with "I have paid".')
    payments: list[BillPaymentOut] = Field(default_factory=list)
    went_on: list[WentOnOut] = Field(default_factory=list)
    over_waits_santim: int = Field(
        default=0, description="What was too much and comes off the shop's next bill."
    )
    comes_off_santim: int = Field(
        default=0,
        description="Of a draft, for staff: what the shop paid too much before, and what comes "
        "off this bill when it is sent.",
    )
    reference_counted: list[ReferenceCountedOut] = Field(
        default_factory=list,
        description="For staff: the reference of `claim` stands beside these payments already.",
    )
    claim: BillClaimOut | None = Field(
        default=None, description="What the shop said last and staff have not looked at yet."
    )
    claims: list[BillClaimOut] = Field(
        default_factory=list, description="What the shop said before, with the answers."
    )
    claim_holds_pause: bool = Field(
        default=False, description="The bill pauses nothing before staff have looked."
    )
    saying_holds_pause: bool = Field(
        default=True, description="Whether “I have paid”, said now, would hold the pause back."
    )
    can_claim: bool = False
    more_time: list[BillMoreTimeOut] = Field(
        default_factory=list, description="The time that staff gave, the newest first (D-189)."
    )
    stops_from: datetime | None = Field(
        default=None,
        description="From when on this bill, still unpaid, stops the shop's new orders; not while "
        "staff look at a payment (`claim_holds_pause`).",
    )
    another_stops: bool = Field(
        default=False, description="Beside this bill another one stops the shop's new orders too."
    )
    more_time_first: date | None = Field(
        default=None,
        description="For staff: the first day that can be given for this bill; null when none can.",
    )
    more_time_last: date | None = None


class PaymentTermsOut(ApiModel):
    # MarkX's telebirr number or bank account, or null until the founder fills it in.
    payment_details: str | None
    # A sent bill is due this many days later; this many days after its due
    # day, still unpaid, the shop's new orders pause (PROVISIONAL P-116-4).
    due_days: int
    pause_after_days: int


class BillsOut(PaymentTermsOut):
    bills: list[BillOut]


class StaffBillsOut(BillsOut):
    more: bool = Field(default=False, description="There are more than these: ask for more.")


class DraftOut(ApiModel):
    id: uuid.UUID
    number: str
    shop_name: str
    month: date
    total_santim: int
    asks_santim: int = Field(
        description="What the shop has to pay once it is sent, without what it paid too much before."
    )
    own: bool = Field(description="Of a shop of whoever asks: another member of staff sends it.")


class DraftsOut(PaymentTermsOut):
    """The drafts of one month, to be sent together (D-193)."""

    month: date | None
    months: list[date] = Field(description="Every month that has drafts, the oldest first.")
    drafts: list[DraftOut]


class SendDraftIn(ApiModel):
    id: uuid.UUID
    asks_santim: int = Field(ge=0, description="What whoever sends it has read that it asks for.")


# A press sends so many at a time, and the page goes on until all are sent: so no shop is held for long,
# and whoever loses the network has sent whole bills.
SEND_AT_ONCE = 25


class SendDraftsIn(ApiModel):
    bills: list[SendDraftIn] = Field(min_length=1, max_length=SEND_AT_ONCE)


class RefusedOut(ApiModel):
    id: uuid.UUID
    code: str


class SentTogetherOut(ApiModel):
    sent: int
    refused: list[RefusedOut] = Field(description="These are still drafts, each with the reason.")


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


Santim = Annotated[int, Field(gt=0, le=payments.AT_MOST_SANTIM)]


class BillPaidIn(ApiModel):
    method: Literal["telebirr", "bank_transfer"]
    reference: str | None = Field(default=None, max_length=payments.REFERENCE_MAX_CHARS)
    amount_santim: Santim | None = Field(
        default=None, description="How much came. Left out: all that is left of the bill."
    )
    paid_on: date | None = None
    seen_santim: int | None = Field(
        default=None, ge=0,
        description="`received_santim` as the page has it: when more was written down since, "
        "nothing is.",
    )  # fmt: skip
    once_more: bool = Field(default=False, description="The bill is paid, and was paid again.")
    same_reference: bool = Field(
        default=False,
        description="Staff have looked: the reference stands beside another payment already, and "
        "this is other money, or the rest of the same transfer.",
    )


class BillClaimIn(ApiModel):
    """ "I have paid": on which day, how, how much, and the payment's reference."""

    paid_on: date
    method: Literal["telebirr", "bank_transfer"]
    amount_santim: Santim
    reference: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    stands: str = Field(
        max_length=80,
        description="`stands` as the page has it: when more has come, or been said or answered "
        "since, this says nothing.",
    )


class BillAnswerIn(ApiModel):
    """What staff found in MarkX's own account of what the shop said."""

    claim_id: uuid.UUID
    found: Literal["all", "part", "nothing"]
    # With `part`: how much came.
    amount_santim: Santim | None = None
    # A word to the shop: needed with `nothing`.
    words: str | None = Field(default=None, max_length=payments.WORDS_MAX_CHARS)


class BillMoreTimeIn(ApiModel):
    until: date = Field(
        description="The last day: after today and after the day on which the bill is due now, at "
        f"most {service.MORE_TIME_AT_MOST} days from today."
    )
    words: str = Field(
        min_length=3, max_length=payments.WORDS_MAX_CHARS, description="The shop reads it."
    )


def _now() -> datetime:
    return datetime.now(UTC)


# -- staff -----------------------------------------------------------------------


@admin_router.get("/fees/rules", response_model=FeeRulesOut)
def fee_rules(staff: FeeChanger, db: Db) -> FeeRulesOut:
    """Every rule, newest first: the one in force now, and any still to come;
    each founding shop's free months, by shop (D-117)."""
    return FeeRulesOut.model_validate({"rules": service.list_rules(db, _now())})


@admin_router.post("/fees/rules", response_model=FeeRuleOut, status_code=201)
def new_fee_rule(body: FeeRuleIn, staff: FeeMaker, request: Request, db: Db) -> FeeRuleOut:
    """A new version of the marketplace-wide rule. It applies to orders placed
    from its start on; a rule is never changed, and never starts in the past. It needs the staff
    password once more, or a staff sign-in of the last ten minutes (D-190); the other super
    administrators are told."""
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


@admin_router.get("/bills", response_model=StaffBillsOut)
def bills(
    staff: MoneyApprover,
    db: Db,
    status: Annotated[Literal["draft", "sent", "paid", "told"] | None, Query()] = None,
    month: Annotated[date | None, Query()] = None,
    number: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
    limit: Annotated[int, more()] = 200,
) -> StaffBillsOut:
    """First those whose shop says that it has paid (`told`: only these), then the newest months; a
    draft waits for staff to review and send it. `number`: the one with that number."""
    bills = service.staff_bills(db, status=status, month=month, number=number, limit=limit + 1)
    return StaffBillsOut.model_validate(
        {"bills": bills[:limit], "more": len(bills) > limit, **service.payment_terms(db)}
    )


# Before `/bills/{bill_id}`, so that "drafts" is not read as an id.
@admin_router.get("/bills/drafts", response_model=DraftsOut)
def drafts_of_a_month(
    staff: MoneyApprover, db: Db, month: Annotated[date | None, Query()] = None
) -> DraftsOut:
    """All drafts of one month with what each asks for: staff look at them, leave single ones out, and
    send the rest together. Without a month, those of the oldest that has any."""
    drafts, months = service.drafts(db, month, staff.user.id)
    return DraftsOut.model_validate(
        {
            "month": drafts[0]["month"] if drafts else month,
            "months": months,
            "drafts": drafts,
            **service.payment_terms(db),
        }
    )


@admin_router.post("/bills/send", response_model=SentTogetherOut)
def send_bills_together(
    body: SendDraftsIn, staff: MoneyApprover, request: Request, db: Db
) -> SentTogetherOut:
    """Each of these goes to its shop as with `/bills/{bill_id}/send`. One that is refused, or asks for
    something else than whoever sends it has read, stays a draft and is named."""
    refused = payments.send_together(
        db, staff.actor(request), [(one.id, one.asks_santim) for one in body.bills], _now()
    )
    return SentTogetherOut(
        sent=len({one.id for one in body.bills}) - len(refused),
        refused=[RefusedOut(id=one, code=code) for one, code in refused],
    )


@admin_router.get("/bills/{bill_id}", response_model=BillDetailOut)
def bill(bill_id: uuid.UUID, staff: MoneyApprover, db: Db) -> BillDetailOut:
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id, _now()), **service.payment_terms(db)}
    )


@admin_router.post("/bills/{bill_id}/send", response_model=BillDetailOut)
def send_bill(bill_id: uuid.UUID, staff: MoneyApprover, request: Request, db: Db) -> BillDetailOut:
    """The shop sees the bill from now on, with its due day, and is told. Refused while it asks for
    money and nobody has written where shops pay MarkX."""
    payments.send_bill(db, staff.actor(request), bill_id, _now())
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id, _now()), **service.payment_terms(db)}
    )


@admin_router.post("/bills/{bill_id}/answer", response_model=BillDetailOut)
def answer_bill_claim(
    bill_id: uuid.UUID, body: BillAnswerIn, staff: MoneyApprover, request: Request, db: Db
) -> BillDetailOut:
    """What staff found of "I have paid": all of it, a part, or nothing. What came is written down
    at once, and the shop is told."""
    payments.answer(
        db, staff.actor(request), bill_id, body.claim_id, found=body.found,
        amount_santim=body.amount_santim, words=body.words, now=_now(),
    )  # fmt: skip
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id, _now()), **service.payment_terms(db)}
    )


@admin_router.post("/bills/{bill_id}/paid", response_model=BillDetailOut)
def bill_paid(
    bill_id: uuid.UUID, body: BillPaidIn, staff: MoneyApprover, request: Request, db: Db
) -> BillDetailOut:
    """The shop paid MarkX, all of the bill or a part, and had not said so: recorded with the
    server's time, never from a screenshot alone. A pause on the shop's new orders is lifted."""
    payments.write_down(
        db, staff.actor(request), bill_id, method=body.method, reference=body.reference,
        amount_santim=body.amount_santim, paid_on=body.paid_on, seen_santim=body.seen_santim,
        once_more=body.once_more, same_reference=body.same_reference, now=_now(),
    )  # fmt: skip
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id, _now()), **service.payment_terms(db)}
    )


@admin_router.post("/bills/{bill_id}/more-time", response_model=BillDetailOut)
def give_more_time(
    bill_id: uuid.UUID, body: BillMoreTimeIn, staff: MoneyApprover, request: Request, db: Db
) -> BillDetailOut:
    """More time for one bill, until a day, with a word that the shop reads. Nothing pauses before the
    morning after that day, and a pause that this bill caused ends at once."""
    payments.give_more_time(
        db, staff.actor(request), bill_id, until=body.until, words=body.words, now=_now()
    )
    return BillDetailOut.model_validate(
        {"bill": service.staff_bill(db, bill_id, _now()), **service.payment_terms(db)}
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


@seller_router.post("/bills/{bill_id}/claim", response_model=BillDetailOut)
def say_paid(
    seller_id: uuid.UUID, bill_id: uuid.UUID, body: BillClaimIn, context: StatementReader,
    request: Request, db: Db,
) -> BillDetailOut:  # fmt: skip
    """ "I have paid": the shop's word, which staff look at. Said again before they have, it
    corrects what was said. Meanwhile the bill pauses nothing."""
    payments.say_paid(
        db, context.principal.actor(request), bill_id, seller_id=context.seller.id,
        **body.model_dump(), now=_now(),
    )  # fmt: skip
    return BillDetailOut.model_validate(
        {"bill": service.shop_bill(db, context.seller.id, bill_id), **service.payment_terms(db)}
    )
