"""MarkX's fee and the shops' monthly bills (D-116; the founder's request of
3 December 2026, part 4).

* **The fee rule.** 3% of every completed sale, capped per shop's part of an
  order (`payments.fees`, D-099), from the rule the migration adds. Staff
  with "change fees" make a new version; a rule is never changed or deleted
  (the database refuses), a version never starts in the past, and each order
  line keeps the rate, rule and cap it was placed with (D-042), so a new
  version never alters a past order or bill.
* **Nothing for a sale that did not stand.** The fee is charged only when a
  shop's part completes (D-045); a part declined, expired, cancelled,
  returned or refunded never completes, so it costs nothing. A completed sale
  that is refunded or returned later (outside MarkX, which moves no money,
  blueprint J.5) has its fee reversed by staff with "approve money": the
  reversal is posted to the ledger and taken off the shop's next bill.
* **The monthly bill.** After each month ends (Addis Ababa time), one draft
  bill per shop with fees or reversals: each completed sale and its fee,
  each reversal, any credit from an earlier bill, and the total. Staff send
  it; the shop sees it and pays MarkX by telebirr or bank transfer to the
  details in `billing.markx_payment_details`; staff record the payment.
  A sale that staff found was delivered although the shop had said otherwise
  (D-134) is billed like any other, by the day it was decided.
* **Overdue.** On the due day an unpaid bill gets one reminder; after
  `billing.pause_after_days` more days it pauses the shop's new orders
  (`sellers.bill_paused_at`) until staff record the payment.
* **Founding shops' free months (D-117).** A sale completed in its shop's
  free founding months (`billing.founding`) costs nothing; it is on the
  month's bill as a free line, so a month of free sales alone still gets
  a bill, of ETB 0, that shows them (PROVISIONAL P-117-5). Such a bill is
  never paid, reminded or paused.
* **Nobody decides their own bill (D-131).** Staff cannot send a bill, mark it
  paid or take back a fee for a shop they belong to, nor take back the fee on
  an order they placed: the rule of D-098. A shop that closed keeps its bills;
  whoever owns it sees what is still to pay (`owed_by`) and opens no new shop
  before it is paid.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, func, or_, select, text
from sqlalchemy.orm import Session

from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability
from markx.audit.service import Actor, record_by
from markx.billing import founding
from markx.billing.models import (
    BillLineKind,
    BillPaymentMethod,
    BillStatus,
    SellerBill,
    SellerBillLine,
)
from markx.core import settings_store
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.money import Money
from markx.notifications import service as notifications
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order, SellerOrder, SellerOrderStatus
from markx.payments import ledger
from markx.payments.models import (
    AccountKind,
    CommissionRule,
    FeeCharge,
    FeeReversalReason,
    RuleScope,
)
from markx.sellers.models import Seller, SellerMember, SellerRole
from markx.trust.conflict import refuse_conflict

logger = logging.getLogger("markx.billing")

# A new rule version: 0% to 20% (a typed "30" for 3% is refused), and a cap
# of at most ETB 1,000,000 or none (PROVISIONAL P-116-2).
MAX_RATE_BPS = 2_000
MAX_CAP_SANTIM = 100_000_000
# A version may start a minute in the past (the form's clock), never earlier.
BACKDATE_SLACK = timedelta(minutes=1)
NOTE_MAX_CHARS = 500  # a fee reversal's note, 3 to 500 (PROVISIONAL P-116-7)
REFERENCE_MAX_CHARS = 120  # a bill payment's reference (PROVISIONAL P-116-6)
# Shops billed per run of the job; the rest follow in the next run.
BILL_BATCH = 200

FEE_RECEIPTS = "markx_fee_receipts"


# -- months ----------------------------------------------------------------------


def month_of(moment: datetime) -> date:
    """The first day of the month this moment falls in, Addis Ababa time."""
    day = moment.astimezone(ADDIS_ABABA).date()
    return day.replace(day=1)


def next_month(month: date) -> date:
    return (month.replace(day=28) + timedelta(days=4)).replace(day=1)


def previous_month(month: date) -> date:
    return (month - timedelta(days=1)).replace(day=1)


def month_bounds(month: date) -> tuple[datetime, datetime]:
    """The month's first moment and the next month's, Addis Ababa time."""
    start = datetime.combine(month, time.min, ADDIS_ABABA)
    return start, datetime.combine(next_month(month), time.min, ADDIS_ABABA)


# -- the fee rule ----------------------------------------------------------------


def rule_in_force(db: Session, at: datetime) -> CommissionRule | None:
    """The marketplace-wide rule for direct orders in force at this moment
    (the one `orders.service.commission_rate` falls back to)."""
    return db.scalar(
        select(CommissionRule)
        .where(
            CommissionRule.scope == RuleScope.DEFAULT,
            CommissionRule.payment_kind == "direct",
            CommissionRule.valid_from <= at,
            (CommissionRule.valid_to.is_(None)) | (CommissionRule.valid_to > at),
        )
        .order_by(CommissionRule.valid_from.desc(), CommissionRule.id.desc())
        .limit(1)
    )


def _in_force(rule: CommissionRule, current: CommissionRule | None, now: datetime) -> bool:
    if rule.scope == RuleScope.FOUNDING:
        # One shop's free months (D-117): in force between their two moments.
        return rule.valid_from <= now and (rule.valid_to is None or now < rule.valid_to)
    return current is not None and rule.id == current.id


def list_rules(db: Session, now: datetime) -> list[dict[str, Any]]:
    """Every rule, newest first, saying which one is in force now and which
    are still to come; a founding shop's free months (D-117) name the shop."""
    current = rule_in_force(db, now)
    rows = db.execute(
        select(CommissionRule, Seller.trade_name)
        .outerjoin(Seller, Seller.id == CommissionRule.seller_id)
        .order_by(CommissionRule.valid_from.desc(), CommissionRule.id.desc())
    ).all()
    return [
        {
            "id": rule.id,
            "scope": rule.scope,
            "payment_kind": rule.payment_kind,
            "rate_bps": rule.rate_bps,
            "cap_santim": rule.cap_santim,
            "valid_from": rule.valid_from,
            "valid_to": rule.valid_to,
            "created_at": rule.created_at,
            "in_force": _in_force(rule, current, now),
            "upcoming": rule.valid_from > now,
            "seller_id": rule.seller_id,
            "shop_name": shop_name,
        }
        for rule, shop_name in rows
    ]


def create_rule(
    db: Session,
    actor: Actor,
    *,
    rate_bps: int,
    cap_santim: int | None,
    valid_from: datetime | None,
    now: datetime,
) -> CommissionRule:
    """A new version of the marketplace-wide rule for direct orders. It
    replaces the one before from `valid_from` (now, or a later moment) and
    applies only to orders placed from then on."""
    if not 0 <= rate_bps <= MAX_RATE_BPS:
        raise ValidationFailed(
            "fee_rule_rate",
            f"The rate must be between 0% and {MAX_RATE_BPS / 100:g}%.",
            details={"max_bps": MAX_RATE_BPS},
        )
    if cap_santim is not None and not 0 < cap_santim <= MAX_CAP_SANTIM:
        raise ValidationFailed(
            "fee_rule_cap",
            "The most a fee may be is above zero and at most ETB 1,000,000, or no cap.",
        )
    starts = valid_from or now
    if starts.tzinfo is None:
        raise ValidationFailed("fee_rule_start", "Give the start with its time zone.")
    if starts < now - BACKDATE_SLACK:
        # A past start would claim a rate for orders already placed (J.8).
        raise ValidationFailed(
            "fee_rule_backdated", "A new rule starts now or later, never in the past."
        )
    rule = CommissionRule(
        scope=RuleScope.DEFAULT.value,
        payment_kind="direct",
        rate_bps=rate_bps,
        cap_santim=cap_santim,
        valid_from=max(starts, now),
        created_by_user_id=actor.user_id,
    )
    db.add(rule)
    db.flush()
    record_by(
        db, actor, "fee_rule.created", "commission_rule", rule.id,
        after={"rate_bps": rate_bps, "cap_santim": cap_santim,
               "valid_from": rule.valid_from.isoformat()},
    )  # fmt: skip
    return rule


# -- reversals -------------------------------------------------------------------


def reverse_fee(
    db: Session,
    actor: Actor,
    seller_order_id: uuid.UUID,
    *,
    reason: str,
    note: str,
    now: datetime,
) -> FeeCharge:
    """Take back the fee on a completed sale the shop refunded or took back
    (blueprint J.5, J.8, D-088 item 4). Once per sale; posted to the ledger
    when there was a fee, and taken off the shop's next bill."""
    if reason not in {r.value for r in FeeReversalReason}:
        raise ValidationFailed(
            "fee_reversal_reason",
            "Say whether the sale was refunded or returned.",
            details={"reasons": [r.value for r in FeeReversalReason]},
        )
    cleaned = " ".join(note.split())
    if not 3 <= len(cleaned) <= NOTE_MAX_CHARS:
        raise ValidationFailed(
            "fee_reversal_note",
            f"Write what happened, in 3 to {NOTE_MAX_CHARS} characters.",
        )
    seller_order = db.scalar(
        select(SellerOrder)
        .where(SellerOrder.id == seller_order_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if seller_order is None:
        raise NotFound("order_not_found", "That order was not found.")
    refuse_conflict(
        db, actor, action="fee.reverse", target_type="seller_order", target_id=seller_order.id,
        seller_ids=[seller_order.seller_id],
        buyer_user_id=db.scalar(
            select(Order.buyer_user_id).where(Order.id == seller_order.order_id)
        ),
    )  # fmt: skip
    charge = db.scalar(
        select(FeeCharge)
        .where(FeeCharge.seller_order_id == seller_order.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if charge is None:
        # Declined, expired, cancelled, returned and refunded parts never
        # complete, so they were never charged (D-045), unless staff decided
        # that one was delivered after all (D-134).
        raise Conflict(
            "fee_not_reversible",
            "Only a completed sale has a fee to take back. An order that ended any other "
            "way was never charged.",
        )
    if charge.reversed_at is not None:
        raise Conflict("fee_already_reversed", "This sale's fee was already taken back.")
    order_code = db.scalar(select(Order.code).where(Order.id == seller_order.order_id))
    if charge.amount_santim > 0:
        charge.reversal_ledger_transaction_id = ledger.reverse_fee(
            db, seller_id=seller_order.seller_id, seller_order_id=seller_order.id,
            fee=Money(charge.amount_santim), order_code=order_code or "",
        ).id  # fmt: skip
    charge.reversed_at = now
    charge.reversal_reason = reason
    charge.reversal_note = cleaned
    charge.reversed_by_user_id = actor.user_id
    db.flush()
    record_by(
        db, actor, "fee.reversed", "seller_order", seller_order.id,
        before={"fee_santim": charge.amount_santim},
        after={"fee_santim": 0, "reason": reason, "note": cleaned},
    )  # fmt: skip
    return charge


# -- preparing bills -------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Line:
    kind: BillLineKind
    happened_at: datetime
    item_value: int
    amount: int
    fee_charge_id: uuid.UUID | None = None
    seller_order_id: uuid.UUID | None = None
    from_bill_id: uuid.UUID | None = None


def _billable_fee() -> ColumnElement[bool]:
    """A fee charge a bill lists: one with a fee, or a free sale of a
    founding shop (D-117), shown at 0. A fee of 0 for any other reason (no
    rule, a 0% rule) is not a line (P-116-3)."""
    return or_(FeeCharge.amount_santim > 0, FeeCharge.free_rule_id.is_not(None))


def _sold_at() -> Any:
    """When a charged sale stood: the day it completed or, of an order that
    ended otherwise, the day staff decided that it was delivered (D-134), when
    its fee was charged."""
    return func.coalesce(SellerOrder.completed_at, FeeCharge.created_at)


def _unbilled_fees(db: Session, seller_id: uuid.UUID, end: datetime) -> list[_Line]:
    """Completed sales with a fee, or free in the shop's founding months,
    completed before `end`, on no bill yet. A sale left out of an earlier
    month (the job did not run) is not lost."""
    billed = select(SellerBillLine.fee_charge_id).where(
        SellerBillLine.kind == BillLineKind.FEE, SellerBillLine.fee_charge_id.is_not(None)
    )
    rows = db.execute(
        select(FeeCharge, _sold_at())
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(
            SellerOrder.seller_id == seller_id,
            _sold_at() < end,
            _billable_fee(),
            FeeCharge.id.not_in(billed),
        )
        .order_by(_sold_at(), FeeCharge.id)
    ).all()
    return [
        _Line(
            BillLineKind.FEE,
            sold_at,
            charge.item_value_santim,
            charge.amount_santim,
            fee_charge_id=charge.id,
            seller_order_id=charge.seller_order_id,
        )
        for charge, sold_at in rows
    ]


def _unbilled_reversals(db: Session, seller_id: uuid.UUID, end: datetime) -> list[_Line]:
    billed = select(SellerBillLine.fee_charge_id).where(
        SellerBillLine.kind == BillLineKind.REVERSAL, SellerBillLine.fee_charge_id.is_not(None)
    )
    charges = db.scalars(
        select(FeeCharge)
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(
            SellerOrder.seller_id == seller_id,
            FeeCharge.reversed_at < end,
            FeeCharge.amount_santim > 0,
            FeeCharge.id.not_in(billed),
        )
        .order_by(FeeCharge.reversed_at, FeeCharge.id)
    )
    return [
        _Line(
            BillLineKind.REVERSAL,
            charge.reversed_at,
            charge.item_value_santim,
            -charge.amount_santim,
            fee_charge_id=charge.id,
            seller_order_id=charge.seller_order_id,
        )
        for charge in charges
        if charge.reversed_at is not None
    ]


def _uncarried_credit(db: Session, seller_id: uuid.UUID, before: date) -> _Line | None:
    """A sent bill that came to less than zero and is on no later bill yet."""
    carried = select(SellerBillLine.from_bill_id).where(SellerBillLine.kind == BillLineKind.CREDIT)
    bill = db.scalar(
        select(SellerBill)
        .where(
            SellerBill.seller_id == seller_id,
            SellerBill.month < before,
            SellerBill.status != BillStatus.DRAFT,
            SellerBill.total_santim < 0,
            SellerBill.id.not_in(carried),
        )
        .order_by(SellerBill.month)
        .limit(1)
    )
    if bill is None:
        return None
    return _Line(
        BillLineKind.CREDIT, month_bounds(bill.month)[1], 0, bill.total_santim,
        from_bill_id=bill.id,
    )  # fmt: skip


def prepare_bill(db: Session, seller_id: uuid.UUID, month: date) -> SellerBill | None:
    """The draft bill for one shop and month, or None when it has no fee, no
    free sale and no reversal to bill (a credit alone waits for the next
    bill), or when the month's bill exists already."""
    exists = db.scalar(
        select(SellerBill.id).where(SellerBill.seller_id == seller_id, SellerBill.month == month)
    )
    if exists is not None:
        return None
    _, end = month_bounds(month)
    lines = _unbilled_fees(db, seller_id, end) + _unbilled_reversals(db, seller_id, end)
    if not lines:
        return None
    credit = _uncarried_credit(db, seller_id, month)
    if credit is not None:
        lines.append(credit)
    fees = sum(line.amount for line in lines if line.kind == BillLineKind.FEE)
    reversals = -sum(line.amount for line in lines if line.kind == BillLineKind.REVERSAL)
    carried = -sum(line.amount for line in lines if line.kind == BillLineKind.CREDIT)
    bill = SellerBill(
        seller_id=seller_id,
        month=month,
        status=BillStatus.DRAFT.value,
        sales_santim=sum(line.item_value for line in lines if line.kind == BillLineKind.FEE),
        fees_santim=fees,
        reversals_santim=reversals,
        credit_santim=carried,
        total_santim=fees - reversals - carried,
    )
    db.add(bill)
    db.flush()
    for line in lines:
        db.add(
            SellerBillLine(
                bill_id=bill.id, kind=line.kind.value, fee_charge_id=line.fee_charge_id,
                seller_order_id=line.seller_order_id, from_bill_id=line.from_bill_id,
                happened_at=line.happened_at, item_value_santim=line.item_value,
                amount_santim=line.amount,
            )
        )  # fmt: skip
    db.flush()
    return bill


def _shops_to_bill(db: Session, month: date, limit: int) -> list[uuid.UUID]:
    """Shops with a fee, a free sale (D-117) or a reversal not yet billed by
    the end of `month`, and no bill for `month` yet."""
    _, end = month_bounds(month)
    fee_billed = select(SellerBillLine.fee_charge_id).where(
        SellerBillLine.kind == BillLineKind.FEE, SellerBillLine.fee_charge_id.is_not(None)
    )
    reversal_billed = select(SellerBillLine.fee_charge_id).where(
        SellerBillLine.kind == BillLineKind.REVERSAL, SellerBillLine.fee_charge_id.is_not(None)
    )
    has_bill = select(SellerBill.seller_id).where(SellerBill.month == month)
    with_fees = (
        select(SellerOrder.seller_id)
        .join(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
        .where(
            _sold_at() < end,
            _billable_fee(),
            FeeCharge.id.not_in(fee_billed),
        )
    )
    with_reversals = (
        select(SellerOrder.seller_id)
        .join(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
        .where(
            FeeCharge.reversed_at < end,
            FeeCharge.amount_santim > 0,
            FeeCharge.id.not_in(reversal_billed),
        )
    )
    candidates = with_fees.union(with_reversals).subquery()
    return list(
        db.scalars(
            select(candidates.c.seller_id)
            .where(candidates.c.seller_id.not_in(has_bill))
            .order_by(candidates.c.seller_id)
            .limit(limit)
        )
    )


def prepare_monthly_bills(db: Session, now: datetime) -> int:
    """The scheduled `billing.prepare_monthly` job: the bills of the month
    that has just ended, as drafts for staff to review (PROVISIONAL P-116-3).
    Safe to run often: each shop's bill for a month is made once. Returns how
    many it made."""
    month = previous_month(month_of(now))
    made = 0
    for seller_id in _shops_to_bill(db, month, BILL_BATCH):
        # Each shop in its own savepoint (as the weekly report, D-086): one
        # that fails is undone alone, logged and tried on the next run.
        try:
            with db.begin_nested():
                if prepare_bill(db, seller_id, month) is not None:
                    made += 1
                db.execute(text("set constraints all immediate"))
        except Exception:
            logger.exception("monthly bill not prepared", extra={"seller_id": str(seller_id)})
    return made


# -- sending, paying, reminding --------------------------------------------------


def _bill_for_update(db: Session, bill_id: uuid.UUID) -> SellerBill:
    bill = db.scalar(
        select(SellerBill)
        .where(SellerBill.id == bill_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if bill is None:
        raise NotFound("bill_not_found", "That bill was not found.")
    return bill


def _refuse_own_bill(db: Session, actor: Actor, bill: SellerBill, action: str) -> None:
    """The one staff conflict check (D-098), for a bill (D-131)."""
    refuse_conflict(
        db, actor, action=action, target_type="seller_bill", target_id=bill.id,
        seller_ids=[bill.seller_id],
    )  # fmt: skip


def _bill_readers(db: Session, seller_id: uuid.UUID) -> list[uuid.UUID]:
    """The shop's members who see its statements (C.3: owner and finance)."""
    roles = [role.value for role in SELLER_PERMISSIONS[SellerCapability.SEE_STATEMENTS]]
    return list(
        db.scalars(
            select(SellerMember.user_id)
            .where(
                SellerMember.seller_id == seller_id,
                SellerMember.is_active,
                SellerMember.role.in_(roles),
            )
            .order_by(SellerMember.created_at)
        )
    )


def _tell_shop(db: Session, bill: SellerBill, template: str) -> None:
    """Identifiers and the month only: the amount is on the bill's page."""
    params = {
        "seller_id": str(bill.seller_id),
        "bill_id": str(bill.id),
        "month": bill.month.isoformat(),
    }
    for user_id in _bill_readers(db, bill.seller_id):
        notifications.notify(db, user_id, template, params)


def send_bill(db: Session, actor: Actor, bill_id: uuid.UUID, now: datetime) -> SellerBill:
    """A draft, reviewed by staff, goes to the shop with its due day."""
    bill = _bill_for_update(db, bill_id)
    _refuse_own_bill(db, actor, bill, "bill.send")
    if bill.status != BillStatus.DRAFT:
        raise Conflict("bill_not_draft", "This bill was already sent.")
    bill.status = BillStatus.SENT.value
    bill.sent_at = now
    bill.sent_by_user_id = actor.user_id
    bill.due_at = now + timedelta(days=settings_store.get_int(db, "billing.due_days"))
    db.flush()
    record_by(
        db, actor, "bill.sent", "seller_bill", bill.id,
        after={"total_santim": bill.total_santim, "due_at": bill.due_at.isoformat()},
    )  # fmt: skip
    _tell_shop(db, bill, "bill.sent")
    return bill


def _overdue_bills(db: Session, seller_id: uuid.UUID) -> int:
    """The shop's other bills that still pause its new orders."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(SellerBill)
            .where(
                SellerBill.seller_id == seller_id,
                SellerBill.status == BillStatus.SENT,
                SellerBill.paused_at.is_not(None),
            )
        )
        or 0
    )


def mark_paid(
    db: Session,
    actor: Actor,
    bill_id: uuid.UUID,
    *,
    method: str,
    reference: str | None,
    now: datetime,
) -> SellerBill:
    """Staff record that the shop paid MarkX. A pause this bill caused is
    lifted at once, unless another unpaid bill still holds one."""
    if method not in {m.value for m in BillPaymentMethod}:
        raise ValidationFailed(
            "bill_payment_method",
            "A bill is paid by telebirr or bank transfer.",
            details={"methods": [m.value for m in BillPaymentMethod]},
        )
    cleaned = " ".join((reference or "").split()) or None
    if cleaned is not None and len(cleaned) > REFERENCE_MAX_CHARS:
        raise ValidationFailed(
            "bill_payment_reference",
            f"The payment's reference is at most {REFERENCE_MAX_CHARS} characters.",
        )
    bill = _bill_for_update(db, bill_id)
    _refuse_own_bill(db, actor, bill, "bill.mark_paid")
    if bill.status == BillStatus.PAID:
        raise Conflict("bill_already_paid", "This bill is already marked paid.")
    if bill.status != BillStatus.SENT:
        raise Conflict("bill_not_sent", "Send the bill to the shop before marking it paid.")
    if bill.total_santim <= 0:
        raise Conflict("bill_nothing_to_pay", "This bill has nothing to pay.")
    seller = db.scalar(
        select(Seller)
        .where(Seller.id == bill.seller_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert seller is not None
    bill.payment_ledger_transaction_id = ledger.post(
        db,
        idempotency_key=f"bill_payment:{bill.id}",
        kind="bill_payment",
        reference_type="seller_bill",
        reference_id=bill.id,
        description=f"Bill for {bill.month:%Y-%m} paid by {method}",
        debits=[(ledger.account(db, FEE_RECEIPTS, kind=AccountKind.ASSET,
                                name="Fees received from shops"), Money(bill.total_santim))],
        credits=[(ledger.seller_receivable(db, bill.seller_id), Money(bill.total_santim))],
    ).id  # fmt: skip
    bill.status = BillStatus.PAID.value
    bill.paid_at = now
    bill.paid_method = method
    bill.paid_reference = cleaned
    bill.paid_by_user_id = actor.user_id
    db.flush()
    record_by(
        db, actor, "bill.paid", "seller_bill", bill.id,
        after={"total_santim": bill.total_santim, "method": method, "reference": cleaned},
    )  # fmt: skip
    if seller.bill_paused_at is not None and _overdue_bills(db, seller.id) == 0:
        seller.bill_paused_at = None
        db.flush()
        record_by(db, actor, "seller.orders_resumed", "seller", seller.id,
                  after={"bill_id": str(bill.id)})  # fmt: skip
    _tell_shop(db, bill, "bill.paid")
    return bill


def remind_and_pause(db: Session, now: datetime) -> int:
    """The scheduled `billing.remind_and_pause` job. A sent bill with
    something to pay: on its due day, one reminder; `billing.pause_after_days`
    later, still unpaid, the shop's new orders pause (PROVISIONAL P-116-4,
    P-116-5). Returns the changes."""
    changed = 0
    reminders = db.scalars(
        select(SellerBill)
        .where(
            SellerBill.status == BillStatus.SENT,
            SellerBill.total_santim > 0,
            SellerBill.due_at <= now,
            SellerBill.reminded_at.is_(None),
        )
        .order_by(SellerBill.due_at, SellerBill.id)
        .limit(BILL_BATCH)
        .with_for_update(skip_locked=True)
    ).all()
    for bill in reminders:
        bill.reminded_at = now
        _tell_shop(db, bill, "bill.overdue")
        changed += 1
    pause_after = timedelta(days=settings_store.get_int(db, "billing.pause_after_days"))
    to_pause = db.scalars(
        select(SellerBill)
        .where(
            SellerBill.status == BillStatus.SENT,
            SellerBill.total_santim > 0,
            SellerBill.reminded_at.is_not(None),
            SellerBill.due_at <= now - pause_after,
            SellerBill.paused_at.is_(None),
        )
        .order_by(SellerBill.due_at, SellerBill.id)
        .limit(BILL_BATCH)
        .with_for_update(skip_locked=True)
    ).all()
    for bill in to_pause:
        seller = db.scalar(
            select(Seller)
            .where(Seller.id == bill.seller_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        assert seller is not None
        bill.paused_at = now
        if seller.bill_paused_at is None:
            seller.bill_paused_at = now
        record_by(
            db, Actor.system(), "seller.orders_paused", "seller", seller.id,
            after={"bill_id": str(bill.id), "month": bill.month.isoformat()},
        )  # fmt: skip
        _tell_shop(db, bill, "bill.paused")
        changed += 1
    db.flush()
    return changed


# -- reading ---------------------------------------------------------------------


def bill_lines(db: Session, bill_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = db.execute(
        select(SellerBillLine, Order.code, FeeCharge.free_rule_id)
        .outerjoin(SellerOrder, SellerOrder.id == SellerBillLine.seller_order_id)
        .outerjoin(Order, Order.id == SellerOrder.order_id)
        .outerjoin(FeeCharge, FeeCharge.id == SellerBillLine.fee_charge_id)
        .where(SellerBillLine.bill_id == bill_id)
        .order_by(SellerBillLine.happened_at, SellerBillLine.id)
    ).all()
    out: list[dict[str, Any]] = []
    for line, code, free_rule_id in rows:
        month = None
        if line.from_bill_id is not None:
            month = db.scalar(select(SellerBill.month).where(SellerBill.id == line.from_bill_id))
        out.append(
            {
                "kind": line.kind,
                "seller_order_id": line.seller_order_id,
                "order_code": code,
                "from_month": month,
                "happened_at": line.happened_at,
                "item_value_santim": line.item_value_santim,
                "amount_santim": line.amount_santim,
                # D-117: a sale completed in the shop's free founding months.
                "free": line.kind == BillLineKind.FEE and free_rule_id is not None,
            }
        )
    return out


def _free_sales(db: Session, bill: SellerBill) -> tuple[int, datetime | None]:
    """How many of the bill's sales were free in the shop's founding months
    (D-117), and the moment those months end."""
    count = int(
        db.scalar(
            select(func.count())
            .select_from(SellerBillLine)
            .join(FeeCharge, FeeCharge.id == SellerBillLine.fee_charge_id)
            .where(
                SellerBillLine.bill_id == bill.id,
                SellerBillLine.kind == BillLineKind.FEE,
                FeeCharge.free_rule_id.is_not(None),
            )
        )
        or 0
    )
    if count == 0:
        return 0, None
    rule = founding.founding_rule(db, bill.seller_id)
    return count, rule.valid_to if rule is not None else None


def bill_out(db: Session, bill: SellerBill, *, with_lines: bool) -> dict[str, Any]:
    store = db.execute(select(Seller.trade_name).where(Seller.id == bill.seller_id)).scalar_one()
    free_sales, free_until = _free_sales(db, bill)
    return {
        "id": bill.id,
        "seller_id": bill.seller_id,
        "shop_name": store,
        "month": bill.month,
        "status": bill.status,
        "sales_santim": bill.sales_santim,
        "fees_santim": bill.fees_santim,
        "reversals_santim": bill.reversals_santim,
        "credit_santim": bill.credit_santim,
        "total_santim": bill.total_santim,
        "created_at": bill.created_at,
        "sent_at": bill.sent_at,
        "due_at": bill.due_at,
        "reminded_at": bill.reminded_at,
        "paused_at": bill.paused_at,
        "paid_at": bill.paid_at,
        "paid_method": bill.paid_method,
        "paid_reference": bill.paid_reference,
        "free_sales": free_sales,
        "free_until": free_until,
        "lines": bill_lines(db, bill.id) if with_lines else [],
    }


def fees_of_month(db: Session, seller_id: uuid.UUID, month: date) -> int:
    """MarkX's fee on the shop's sales completed in this month so far, without
    those taken back since: what the month's bill will charge for them."""
    start, end = month_bounds(month)
    return int(
        db.scalar(
            select(func.coalesce(func.sum(FeeCharge.amount_santim), 0))
            .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
            .where(
                SellerOrder.seller_id == seller_id,
                SellerOrder.status == SellerOrderStatus.COMPLETED,
                SellerOrder.completed_at >= start,
                SellerOrder.completed_at < end,
                FeeCharge.reversed_at.is_(None),
            )
        )
        or 0
    )


def to_pay(db: Session, seller_id: uuid.UUID) -> tuple[int, int, datetime | None]:
    """The bills the shop has to pay: how many, how much together, and the
    day the first of them is due."""
    count, total, due_at = db.execute(
        select(
            func.count(), func.coalesce(func.sum(SellerBill.total_santim), 0),
            func.min(SellerBill.due_at),
        ).where(
            SellerBill.seller_id == seller_id,
            SellerBill.status == BillStatus.SENT,
            SellerBill.total_santim > 0,
        )
    ).one()  # fmt: skip
    return int(count), int(total), due_at


def founding_free_until(db: Session, seller_id: uuid.UUID) -> datetime | None:
    """When the shop's free founding months end (or ended), if it has them."""
    rule = founding.founding_rule(db, seller_id)
    return rule.valid_to if rule is not None else None


def payment_details(db: Session) -> str | None:
    """Where shops pay MarkX: the founder's setting, empty until filled."""
    value = settings_store.get_setting(db, "billing.markx_payment_details")
    text_value = str(value).strip()
    return text_value or None


def owned_shops(user_id: uuid.UUID) -> Select[uuid.UUID]:
    """Every shop this person opened, closed ones too."""
    return select(SellerMember.seller_id).where(
        SellerMember.user_id == user_id, SellerMember.role == SellerRole.OWNER
    )


def _unpaid() -> list[ColumnElement[bool]]:
    """A bill the shop was sent and has not paid. A draft is not one: the
    shop does not know of it yet."""
    return [SellerBill.status == BillStatus.SENT, SellerBill.total_santim > 0]


@dataclass(frozen=True, slots=True)
class Owed:
    """What a person's shops owe MarkX on balance (D-131)."""

    # To be paid, each in full.
    bills: list[SellerBill]
    # What MarkX owes them besides: fees taken back that are on no later bill.
    credit_santim: int


def owed_by(db: Session, user_id: uuid.UUID, now: datetime) -> Owed:
    """The bills that a person's shops still have to pay, the oldest first,
    those of a closed shop too. A bill that MarkX's own debt to them covers is
    none of these: a fee that was taken back after its bill was sent is set
    against it, for a closed shop gets no later bill it could come off
    (PROVISIONAL P-131-6). It covers whole bills only, the oldest first: every
    other is paid, and recorded, in full, so that nothing counts twice."""
    bills = list(
        db.scalars(
            select(SellerBill)
            .where(SellerBill.seller_id.in_(owned_shops(user_id)), *_unpaid())
            .order_by(SellerBill.month, SellerBill.id)
        )
    )
    if not bills:
        return Owed([], 0)
    credit = sum(credit_of(db, shop, now) for shop in db.scalars(owned_shops(user_id)))
    to_pay = []
    for bill in bills:
        if bill.total_santim <= credit:
            credit -= bill.total_santim
        else:
            to_pay.append(bill)
    return Owed(to_pay, credit)


def owes(db: Session, user_id: uuid.UUID) -> bool:
    return bool(owed_by(db, user_id, datetime.now(UTC)).bills)


def credit_of(db: Session, seller_id: uuid.UUID, now: datetime) -> int:
    """What MarkX owes a shop: bills that came to less than nothing and are on
    no later bill, and fees taken back since the last one."""
    carried = select(SellerBillLine.from_bill_id).where(SellerBillLine.kind == BillLineKind.CREDIT)
    below = db.scalar(
        select(func.coalesce(func.sum(SellerBill.total_santim), 0)).where(
            SellerBill.seller_id == seller_id,
            SellerBill.total_santim < 0,
            SellerBill.id.not_in(carried),
        )
    )
    return -int(below or 0) + max(0, -not_billed_yet(db, seller_id, now))


def open_bills(db: Session, seller_id: uuid.UUID) -> list[SellerBill]:
    """For staff: the shop's bills not paid yet, drafts included."""
    return list(
        db.scalars(
            select(SellerBill)
            .where(
                SellerBill.seller_id == seller_id,
                SellerBill.status != BillStatus.PAID,
                SellerBill.total_santim > 0,
            )
            .order_by(SellerBill.month)
        )
    )


def not_billed_yet(db: Session, seller_id: uuid.UUID, now: datetime) -> int:
    """MarkX's fees on completed sales that are on no bill yet, less those taken
    back since: what a shop's next bill would come to."""
    lines = _unbilled_fees(db, seller_id, now) + _unbilled_reversals(db, seller_id, now)
    return sum(line.amount for line in lines)


def payment_terms(db: Session) -> dict[str, Any]:
    """What every bill page shows beside the bills: where to pay MarkX, and
    the overdue rule as the settings hold it now (PROVISIONAL P-116-4)."""
    return {
        "payment_details": payment_details(db),
        "due_days": settings_store.get_int(db, "billing.due_days"),
        "pause_after_days": settings_store.get_int(db, "billing.pause_after_days"),
    }


def staff_bills(
    db: Session, *, status: str | None, month: date | None, limit: int = 200
) -> list[dict[str, Any]]:
    query = select(SellerBill).order_by(SellerBill.month.desc(), SellerBill.created_at.desc())
    if status is not None:
        if status not in {s.value for s in BillStatus}:
            raise ValidationFailed("bill_status", "Unknown bill status.")
        query = query.where(SellerBill.status == status)
    if month is not None:
        query = query.where(SellerBill.month == month.replace(day=1))
    return [bill_out(db, bill, with_lines=False) for bill in db.scalars(query.limit(limit))]


def staff_bill(db: Session, bill_id: uuid.UUID) -> dict[str, Any]:
    bill = db.get(SellerBill, bill_id)
    if bill is None:
        raise NotFound("bill_not_found", "That bill was not found.")
    return bill_out(db, bill, with_lines=True)


def shop_bills(db: Session, seller_id: uuid.UUID) -> list[dict[str, Any]]:
    """A shop sees its bills once staff sent them; never a draft."""
    bills = db.scalars(
        select(SellerBill)
        .where(SellerBill.seller_id == seller_id, SellerBill.status != BillStatus.DRAFT)
        .order_by(SellerBill.month.desc())
    )
    return [bill_out(db, bill, with_lines=False) for bill in bills]


def shop_bill(db: Session, seller_id: uuid.UUID, bill_id: uuid.UUID) -> dict[str, Any]:
    bill = db.get(SellerBill, bill_id)
    if bill is None or bill.seller_id != seller_id or bill.status == BillStatus.DRAFT:
        # Another shop's bill, or a draft, looks exactly like none.
        raise NotFound("bill_not_found", "That bill was not found.")
    return bill_out(db, bill, with_lines=True)
