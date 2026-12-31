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
  details in `billing.markx_payment_details`, with the bill's number beside the
  payment, and says so; staff look, and record what came (`payments`, D-175).
  A sale that staff found was delivered although the shop had said otherwise
  (D-134) is billed like any other, by the day it was decided.
* **Overdue.** On the due day an unpaid bill gets one reminder; after
  `billing.pause_after_days` more days it pauses the shop's new orders
  (`sellers.bill_paused_at`) until staff record the payment. The first part that
  comes gives days for the rest, no later one does; staff can give more time for
  one bill (`payments.give_more_time`, D-189).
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
import re
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, exists, func, or_, select, text
from sqlalchemy.orm import Session, aliased

from markx.accounts.permissions import SELLER_PERMISSIONS, SellerCapability
from markx.audit.service import Actor, record_by
from markx.billing import founding
from markx.billing.models import (
    BillCarried,
    BillClaim,
    BillLineKind,
    BillMoreTime,
    BillPayment,
    BillStatus,
    ClaimAnswer,
    SellerBill,
    SellerBillLine,
)
from markx.core import settings_store
from markx.core.errors import Conflict, NotFound, ValidationFailed
from markx.core.money import Money
from markx.core.phone import plain_digits
from markx.notifications import service as notifications
from markx.notifications import step_texts, steps
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order, SellerOrder
from markx.payments import ledger
from markx.payments.models import (
    CommissionRule,
    FeeCharge,
    FeeReversalReason,
    RuleScope,
)
from markx.sellers.models import Seller, SellerMember, SellerRole, SellerStatus, Store
from markx.trust.conflict import refuse_conflict

logger = logging.getLogger("markx.billing")

# The staff's list of the bills whose shop says that it has paid (D-175).
TOLD = "told"

# A new rule version: 0% to 20% (a typed "30" for 3% is refused), and a cap
# of at most ETB 1,000,000 or none (PROVISIONAL P-116-2).
MAX_RATE_BPS = 2_000
MAX_CAP_SANTIM = 100_000_000
# A version may start a minute in the past (the form's clock), never earlier.
BACKDATE_SLACK = timedelta(minutes=1)
NOTE_MAX_CHARS = 500  # a fee reversal's note, 3 to 500 (PROVISIONAL P-116-7)
# So many reminders, and so many pauses, at a time, one piece after another (D-193): the bills of a month
# go out together, and so fall due together.
BILL_BATCH = 50
# The drafts of a month are made so many at a time, one piece after another (D-193).
PREPARE_BATCH = 50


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
    steps.tell_super_administrators(
        db, actor, step_texts.FEE_RULE, rate_bps=rate_bps, cap_santim=cap_santim,
        valid_from=rule.valid_from.isoformat(),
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


def _on_a_bill(kind: BillLineKind) -> ColumnElement[bool]:
    """Asked for each charge alone, by its index: a list of all that were ever billed was gone
    through for every shop (D-193)."""
    return exists().where(SellerBillLine.fee_charge_id == FeeCharge.id, SellerBillLine.kind == kind)


def _fee_not_billed(end: datetime) -> ColumnElement[bool]:
    return and_(_sold_at() < end, _billable_fee(), ~_on_a_bill(BillLineKind.FEE))


def _reversal_not_billed(end: datetime) -> ColumnElement[bool]:
    return and_(
        FeeCharge.reversed_at < end,
        FeeCharge.amount_santim > 0,
        ~_on_a_bill(BillLineKind.REVERSAL),
    )


def _unbilled_fees(
    db: Session, seller_id: uuid.UUID, end: datetime, *held: ColumnElement[bool]
) -> list[_Line]:
    """Completed sales with a fee, or free in the shop's founding months,
    completed before `end`, on no bill yet. A sale left out of an earlier
    month (the job did not run) is not lost. `held`: only of these sales."""
    rows = db.execute(
        select(FeeCharge, _sold_at())
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(SellerOrder.seller_id == seller_id, _fee_not_billed(end), *held)
        .order_by(_sold_at(), FeeCharge.id)
        .execution_options(populate_existing=True)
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


def _unbilled_reversals(
    db: Session, seller_id: uuid.UUID, end: datetime, *held: ColumnElement[bool]
) -> list[_Line]:
    charges = db.scalars(
        select(FeeCharge)
        .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
        .where(SellerOrder.seller_id == seller_id, _reversal_not_billed(end), *held)
        .order_by(FeeCharge.reversed_at, FeeCharge.id)
        .execution_options(populate_existing=True)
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


def _hold_sales(db: Session, seller_id: uuid.UUID, end: datetime) -> list[uuid.UUID]:
    """The sales whose fee, or whose fee that was taken back, comes on the shop's next bill, held in
    the order of their ids: before the fees themselves, as whoever takes a fee back holds them. A line
    of a bill holds both, and in the other order the two could wait for each other (D-189)."""
    return list(
        db.scalars(
            select(SellerOrder.id)
            .join(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
            .where(
                SellerOrder.seller_id == seller_id,
                or_(_fee_not_billed(end), _reversal_not_billed(end)),
            )
            .order_by(SellerOrder.id)
            .with_for_update(read=True, key_share=True, of=SellerOrder)
        )
    )


def prepare_bill(db: Session, seller_id: uuid.UUID, month: date) -> SellerBill | None:
    """The draft bill for one shop and month, or None when it has no fee, no
    free sale and no reversal to bill (a credit alone waits for the next
    bill), or when the month's bill exists already."""
    made = db.scalar(
        select(SellerBill.id).where(SellerBill.seller_id == seller_id, SellerBill.month == month)
    )
    if made is not None:
        return None
    _, end = month_bounds(month)
    # What comes meanwhile is on the next bill.
    held = SellerOrder.id.in_(_hold_sales(db, seller_id, end))
    lines = _unbilled_fees(db, seller_id, end, held) + _unbilled_reversals(db, seller_id, end, held)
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
    has_bill = select(SellerBill.seller_id).where(SellerBill.month == month)
    with_fees = (
        select(SellerOrder.seller_id)
        .join(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
        .where(_fee_not_billed(end))
    )
    with_reversals = (
        select(SellerOrder.seller_id)
        .join(FeeCharge, FeeCharge.seller_order_id == SellerOrder.id)
        .where(_reversal_not_billed(end))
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
    for seller_id in _shops_to_bill(db, month, PREPARE_BATCH):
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


def hold_bill(db: Session, bill_id: uuid.UUID) -> tuple[Seller, SellerBill]:
    """A bill and its shop, both locked: always the shop first, then its bills in the order of
    their months. So two that change what one shop owes come one after the other."""
    seller_id = db.scalar(select(SellerBill.seller_id).where(SellerBill.id == bill_id))
    seller = _hold_shop(db, seller_id) if seller_id is not None else None
    if seller is None:
        raise NotFound("bill_not_found", "That bill was not found.")
    bill = db.scalar(
        select(SellerBill)
        .where(SellerBill.id == bill_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    assert bill is not None, "a bill is never deleted"
    return seller, bill


def _hold_shop(db: Session, seller_id: uuid.UUID, *, wait: bool = True) -> Seller | None:
    return db.scalar(
        select(Seller)
        .where(Seller.id == seller_id)
        .with_for_update(key_share=True, skip_locked=not wait)
        .execution_options(populate_existing=True)
    )


def refuse_own_bill(db: Session, actor: Actor, bill: SellerBill, action: str) -> None:
    """The one staff conflict check (D-098), for a bill (D-131)."""
    refuse_conflict(
        db, actor, action=action, target_type="seller_bill", target_id=bill.id,
        seller_ids=[bill.seller_id],
    )  # fmt: skip


def _who_may(db: Session, seller_id: uuid.UUID, capability: SellerCapability) -> list[uuid.UUID]:
    roles = [role.value for role in SELLER_PERMISSIONS[capability]]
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


def _bill_readers(db: Session, seller_id: uuid.UUID) -> list[uuid.UUID]:
    """The shop's members who see its statements (C.3: owner and finance). Of a shop that has
    closed its owner alone: nobody else can open its bills any more (D-131)."""
    closed = db.scalar(select(Seller.status).where(Seller.id == seller_id)) == SellerStatus.CLOSED
    what = SellerCapability.TRANSFER_OR_CLOSE if closed else SellerCapability.SEE_STATEMENTS
    return _who_may(db, seller_id, what)


def tell_who_handles_orders(db: Session, seller: Seller, template: str) -> None:
    """New orders stop, or go on, because of a bill: whoever handles the shop's orders and does not
    see its bills hears that alone, with no word of the sum (D-187)."""
    readers = set(_bill_readers(db, seller.id))
    name = db.scalar(select(Store.name).where(Store.seller_id == seller.id)) or seller.trade_name
    for user_id in _who_may(db, seller.id, SellerCapability.HANDLE_ORDERS):
        if user_id not in readers:
            notifications.notify(
                db, user_id, template,
                {"seller_id": str(seller.id), "shop_name": name},
            )  # fmt: skip


def tell_shop(db: Session, bill: SellerBill, template: str) -> None:
    """Identifiers and the month only: the amount is on the bill's page."""
    params = {
        "seller_id": str(bill.seller_id),
        "bill_id": str(bill.id),
        "month": bill.month.isoformat(),
    }
    for user_id in _bill_readers(db, bill.seller_id):
        notifications.notify(db, user_id, template, params)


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


def is_stopped(seller: Seller) -> bool:
    """New orders of this shop are stopped by a bill. Of one that is closed nothing is stopped."""
    return seller.bill_paused_at is not None and seller.status != SellerStatus.CLOSED


def another_stops(db: Session, bill: SellerBill) -> bool:
    """Whether another bill than this one stops the shop's new orders, alone or beside it."""
    this = bill.status == BillStatus.SENT and bill.paused_at is not None
    return _overdue_bills(db, bill.seller_id) > int(this)


def lift_pause(db: Session, actor: Actor, seller: Seller, bill: SellerBill) -> bool:
    """This bill pauses nothing any more: the shop's new orders go on at once, unless another
    unpaid bill still holds a pause. Returns whether they go on again, which the caller tells
    whoever sees the bill; those who handle orders hear it here. Of a shop that is closed nothing
    goes on."""
    if bill.status == BillStatus.SENT and bill.paused_at is not None:
        # Not paid yet: it may pause them once more later.
        bill.paused_at = None
        db.flush()
    if seller.bill_paused_at is None or _overdue_bills(db, seller.id) > 0:
        return False
    seller.bill_paused_at = None
    db.flush()
    if seller.status == SellerStatus.CLOSED:
        return False
    record_by(db, actor, "seller.orders_resumed", "seller", seller.id,
              after={"bill_id": str(bill.id)})  # fmt: skip
    tell_who_handles_orders(db, seller, "seller.orders_resumed")
    return True


# PROVISIONAL (P-175-1): how often staff may have answered that nothing came before one more "I
# have paid" for the same bill holds the pause back no longer. Named by the founder.
NOTHING_CAME_AT_MOST = 2


def claim_waits(bill_id: Any = SellerBill.id) -> ColumnElement[bool]:
    """The shop has said that it paid this bill, and staff have not looked yet (D-175)."""
    return exists().where(
        BillClaim.bill_id == bill_id,
        BillClaim.answered_at.is_(None),
        BillClaim.replaced_at.is_(None),
    )


def _nothing_came(bill_id: Any = SellerBill.id) -> Any:
    """How often staff have answered that nothing came, since money really came for this bill: with
    each payment, and with what was too much of another one, the count begins again (D-189)."""
    money = [
        exists()
        .where(came.bill_id == BillClaim.bill_id, came.created_at >= BillClaim.answered_at)
        .correlate(BillClaim)
        for came in (BillPayment, BillCarried)
    ]
    return (
        select(func.count())
        .select_from(BillClaim)
        .where(BillClaim.bill_id == bill_id, BillClaim.answer == ClaimAnswer.NOTHING, ~or_(*money))
        .correlate(SellerBill)
        .scalar_subquery()
    )


def nothing_came(db: Session, bill: SellerBill) -> int:
    """`_nothing_came`, of one bill."""
    return int(db.scalar(select(_nothing_came(bill.id))) or 0)


def found_nothing_too_often(db: Session, bill: SellerBill) -> bool:
    """Staff have looked so often for this bill's money and found none that "I have paid" holds
    nothing back any more: only the money does."""
    return nothing_came(db, bill) >= NOTHING_CAME_AT_MOST


def held_back(bill_id: Any = SellerBill.id) -> ColumnElement[bool]:
    """While staff have not looked, a bill neither reminds nor pauses; not after they have found
    nothing twice."""
    return and_(claim_waits(bill_id), _nothing_came(bill_id) < NOTHING_CAME_AT_MOST)


def pay_by() -> ColumnElement[datetime]:
    """`SellerBill.pay_by` in a query."""
    # `greatest` leaves out what is empty.
    return func.greatest(
        func.coalesce(SellerBill.rest_due_at, SellerBill.due_at), SellerBill.more_time_at
    )


def _to_remind(now: datetime) -> list[ColumnElement[bool]]:
    return [
        *unpaid(),
        pay_by() <= now,
        SellerBill.reminded_at.is_(None),
        SellerBill.told_at.is_(None),
        ~held_back(),
    ]


def _to_pause(now: datetime, pause_after: timedelta) -> list[ColumnElement[bool]]:
    return [
        *unpaid(),
        or_(SellerBill.reminded_at.is_not(None), SellerBill.told_at.is_not(None)),
        SellerBill.due_at <= now - pause_after,
        or_(SellerBill.no_pause_before.is_(None), SellerBill.no_pause_before <= now),
        SellerBill.paused_at.is_(None),
        ~held_back(),
    ]


def _each_due(
    db: Session, due: list[ColumnElement[bool]], act: Callable[[Seller, SellerBill], None]
) -> int:
    """Does something with each bill of which `due` is true, with its shop and the bill locked.
    Somebody who changes one of them at this moment comes first: it is looked at again on the
    next run."""
    done = 0
    for bill_id, seller_id in db.execute(
        select(SellerBill.id, SellerBill.seller_id)
        .where(*due)
        .order_by(SellerBill.due_at, SellerBill.id)
        .limit(BILL_BATCH)
    ).all():
        seller = _hold_shop(db, seller_id, wait=False)
        bill = (
            db.scalar(
                select(SellerBill)
                .where(SellerBill.id == bill_id, *due)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
            if seller is not None
            else None
        )
        if seller is None or bill is None:
            continue
        act(seller, bill)
        done += 1
    db.flush()
    return done


def remind_and_pause(db: Session, now: datetime) -> int:
    """The scheduled `billing.remind_and_pause` job. A sent bill with
    something to pay: on its due day, one reminder; `billing.pause_after_days`
    later, still unpaid, the shop's new orders pause (PROVISIONAL P-116-4,
    P-116-5). A shop that said it has paid is neither reminded nor paused before
    staff have looked, and has its days for the rest once a part came (D-175). To one that
    staff gave more time the bill is due on the last day of it, with a reminder of its own, and it
    pauses nothing before the morning after (D-189).
    A shop that has closed owes its bill all the same (D-131), but there is nothing
    to pause: it hears on the same days that the bill is still to be paid (D-187).
    Returns the changes."""

    def remind(seller: Seller, bill: SellerBill) -> None:
        bill.reminded_at = now
        if seller.status == SellerStatus.CLOSED:
            tell_shop(db, bill, "bill.overdue_closed")
        elif found_nothing_too_often(db, bill):
            tell_shop(db, bill, "bill.overdue_nothing_came")
        else:
            tell_shop(db, bill, "bill.overdue")

    def pause(seller: Seller, bill: SellerBill) -> None:
        bill.paused_at = now
        if seller.status == SellerStatus.CLOSED:
            tell_shop(db, bill, "bill.unpaid_closed")
            return
        first = seller.bill_paused_at is None
        if first:
            seller.bill_paused_at = now
        record_by(
            db, Actor.system(), "seller.orders_paused", "seller", seller.id,
            after={"bill_id": str(bill.id), "month": bill.month.isoformat()},
        )  # fmt: skip
        found_nothing = found_nothing_too_often(db, bill)
        tell_shop(db, bill, "bill.paused_nothing_came" if found_nothing else "bill.paused")
        if first:  # another bill may have stopped them before: they hear it once
            tell_who_handles_orders(db, seller, "seller.orders_paused")

    pause_after = timedelta(days=settings_store.get_int(db, "billing.pause_after_days"))
    changed = _each_due(db, _to_remind(now), remind)
    return changed + _each_due(db, _to_pause(now, pause_after), pause)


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


def _came(db: Session, bills: Sequence[SellerBill]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """What came of each bill, the first first: the payments for it, each with what was too much of
    it, and what was too much of an earlier payment and came off this bill (D-175)."""
    ids = [bill.id for bill in bills]
    if not ids:
        return {}
    out: dict[uuid.UUID, list[dict[str, Any]]] = {}
    paid = db.execute(
        select(BillPayment).where(BillPayment.bill_id.in_(ids)).order_by(BillPayment.id)
    ).scalars()
    for payment in paid:
        out.setdefault(payment.bill_id, []).append(
            {
                "kind": "paid",
                "at": payment.created_at,
                "amount_santim": payment.amount_santim,
                "for_bill_santim": payment.for_bill_santim,
                "over_santim": payment.amount_santim - payment.for_bill_santim,
                "method": payment.method,
                "reference": payment.reference,
                "paid_on": payment.paid_on,
            }
        )
    earlier = aliased(SellerBill)
    for carried, number, month in db.execute(
        select(BillCarried, earlier.number, earlier.month)
        .join(BillPayment, BillPayment.id == BillCarried.payment_id)
        .join(earlier, earlier.id == BillPayment.bill_id)
        .where(BillCarried.bill_id.in_(ids))
        .order_by(BillCarried.id)
    ).all():
        out.setdefault(carried.bill_id, []).append(
            {
                "kind": "carried",
                "at": carried.created_at,
                "amount_santim": carried.amount_santim,
                "for_bill_santim": carried.amount_santim,
                "over_santim": 0,
                "from_number": number,
                "from_month": month,
            }
        )
    return {bill_id: sorted(all_, key=lambda one: one["at"]) for bill_id, all_ in out.items()}


def _went_on(db: Session, bills: Sequence[SellerBill]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """Off which later bills came what was too much of the payments for each of these."""
    later = aliased(SellerBill)
    out: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for bill_id, amount, number, month in db.execute(
        select(BillPayment.bill_id, BillCarried.amount_santim, later.number, later.month)
        .join(BillCarried, BillCarried.payment_id == BillPayment.id)
        .join(later, later.id == BillCarried.bill_id)
        .where(BillPayment.bill_id.in_([bill.id for bill in bills]))
        .order_by(BillCarried.id)
    ).all():
        out.setdefault(bill_id, []).append(
            {"amount_santim": amount, "number": number, "month": month}
        )
    return out


def paid_too_much(db: Session, seller_id: uuid.UUID) -> list[tuple[BillPayment, int]]:
    """The payments of a shop of which something was too much and is on no later bill yet, the
    oldest first, with how much that is."""
    used = (
        select(func.coalesce(func.sum(BillCarried.amount_santim), 0))
        .where(BillCarried.payment_id == BillPayment.id)
        .correlate(BillPayment)
        .scalar_subquery()
    )
    over = BillPayment.amount_santim - BillPayment.for_bill_santim - used
    return [
        (payment, int(waits))
        for payment, waits in db.execute(
            select(BillPayment, over)
            .join(SellerBill, SellerBill.id == BillPayment.bill_id)
            .where(SellerBill.seller_id == seller_id, over > 0)
            .order_by(BillPayment.id)
        ).all()
    ]


def _said(db: Session, bills: Sequence[SellerBill]) -> dict[uuid.UUID, list[BillClaim]]:
    """What the shop said of paying each bill, without what it corrected itself."""
    out: dict[uuid.UUID, list[BillClaim]] = {}
    for claim in db.scalars(
        select(BillClaim)
        .where(BillClaim.bill_id.in_([bill.id for bill in bills]), BillClaim.replaced_at.is_(None))
        .order_by(BillClaim.id)
    ):
        out.setdefault(claim.bill_id, []).append(claim)
    return out


def claim_out(claim: BillClaim) -> dict[str, Any]:
    return {
        "id": claim.id,
        "said_at": claim.created_at,
        "paid_on": claim.paid_on,
        "method": claim.method,
        "amount_santim": claim.amount_santim,
        "reference": claim.reference,
        "answer": claim.answer,
        "answered_at": claim.answered_at,
        "answer_words": claim.answer_words,
    }


def _more_time(db: Session, bills: Sequence[SellerBill]) -> dict[uuid.UUID, list[dict[str, Any]]]:
    """The time that staff gave for each bill, the newest first (D-189)."""
    out: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for one in db.scalars(
        select(BillMoreTime)
        .where(BillMoreTime.bill_id.in_([bill.id for bill in bills]))
        .order_by(BillMoreTime.id.desc())
    ):
        out.setdefault(one.bill_id, []).append(
            {"until": one.until, "words": one.words, "at": one.created_at}
        )
    return out


def _stops_from(bill: SellerBill, pause_after: timedelta) -> datetime | None:
    """From when on this bill, still unpaid, stops the shop's new orders: `_to_pause`, for its page. The
    days for the rest and the time that staff gave are in it, which the general rule does not know."""
    if bill.status != BillStatus.SENT or bill.total_santim <= 0 or bill.due_at is None:
        return None
    return max(bill.due_at + pause_after, bill.no_pause_before or bill.due_at)


def bill_out(db: Session, bill: SellerBill, *, with_lines: bool) -> dict[str, Any]:
    return bills_out(db, [bill], with_lines=with_lines)[0]


def bills_out(
    db: Session, bills: Sequence[SellerBill], *, with_lines: bool = False
) -> list[dict[str, Any]]:
    """Each bill as the shop and staff read it, with every payment and what the shop said."""
    if not bills:
        return []
    names = dict(
        db.execute(
            select(Seller.id, Seller.trade_name).where(
                Seller.id.in_({bill.seller_id for bill in bills})
            )
        ).all()
    )
    came, went_on, said = _came(db, bills), _went_on(db, bills), _said(db, bills)
    more_time = _more_time(db, bills)
    pause_after = timedelta(days=settings_store.get_int(db, "billing.pause_after_days"))
    return [
        {
            **_one_bill(db, bill, with_lines=with_lines),
            "shop_name": names[bill.seller_id],
            **_how_it_is_paid(
                bill, came.get(bill.id, []), went_on.get(bill.id, []), said.get(bill.id, [])
            ),
            "more_time": more_time.get(bill.id, []),
            "stops_from": _stops_from(bill, pause_after),
            "another_stops": bill.paused_at is not None and another_stops(db, bill),
        }
        for bill in bills
    ]


def received(came: list[dict[str, Any]]) -> int:
    return sum(one["amount_santim"] for one in came)


def stands(came: list[dict[str, Any]], said: list[BillClaim]) -> str:
    """How a bill stands with its payments, in a few signs: what has come, how often staff have
    answered, and the word that waits for them. A page sends back what it has read."""
    waits = said[-1] if said and said[-1].answered_at is None else None
    answered = sum(claim.answered_at is not None for claim in said)
    return f"{received(came)}.{answered}.{waits.id if waits is not None else ''}"


def came_and_said(db: Session, bill: SellerBill) -> tuple[list[dict[str, Any]], list[BillClaim]]:
    return _came(db, [bill]).get(bill.id, []), _said(db, [bill]).get(bill.id, [])


def _how_it_is_paid(
    bill: SellerBill, came: list[dict[str, Any]], went_on: list[dict[str, Any]],
    said: list[BillClaim],
) -> dict[str, Any]:  # fmt: skip
    waits = said[-1] if said and said[-1].answered_at is None else None
    # Since money came last, as `_nothing_came`.
    last = max((one["at"] for one in came), default=None)
    nothing = sum(
        claim.answer == ClaimAnswer.NOTHING
        and claim.answered_at is not None
        and (last is None or claim.answered_at > last)
        for claim in said
    )
    over = sum(one["over_santim"] for one in came)
    return {
        "came_santim": bill.came_santim,
        "left_santim": bill.left_santim,
        # Everything that has come for this bill, by its own payments and from earlier ones, also
        # what was too much: what a page has read goes back with "write down", so that nothing is
        # written down twice.
        "received_santim": received(came),
        "stands": stands(came, said),
        "payments": came,
        # What was too much, off which bills it came, and what still waits for the next one.
        "went_on": went_on,
        "over_waits_santim": over - sum(one["amount_santim"] for one in went_on),
        "claim": claim_out(waits) if waits is not None else None,
        "claims": [claim_out(claim) for claim in said if claim.answered_at is not None],
        "claim_holds_pause": waits is not None and nothing < NOTHING_CAME_AT_MOST,
        # Whether "I have paid", said now, would hold it back (D-187).
        "saying_holds_pause": nothing < NOTHING_CAME_AT_MOST,
        "can_claim": bill.total_santim > 0 and bill.status != BillStatus.DRAFT,
    }


def _one_bill(db: Session, bill: SellerBill, *, with_lines: bool) -> dict[str, Any]:
    free_sales, free_until = _free_sales(db, bill)
    return {
        "id": bill.id,
        "number": bill.number,
        "seller_id": bill.seller_id,
        "month": bill.month,
        "status": bill.status,
        "sales_santim": bill.sales_santim,
        "fees_santim": bill.fees_santim,
        "reversals_santim": bill.reversals_santim,
        "credit_santim": bill.credit_santim,
        "total_santim": bill.total_santim,
        "created_at": bill.created_at,
        "sent_at": bill.sent_at,
        # Of what is left, once a part came; or the last day of the time that staff gave.
        "due_at": bill.pay_by,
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
    """MarkX's fee on the shop's sales of this month so far (`_sold_at`), without
    those taken back since: what the month's bill will charge for them."""
    start, end = month_bounds(month)
    return int(
        db.scalar(
            select(func.coalesce(func.sum(FeeCharge.amount_santim), 0))
            .join(SellerOrder, SellerOrder.id == FeeCharge.seller_order_id)
            .where(
                SellerOrder.seller_id == seller_id,
                _sold_at() >= start,
                _sold_at() < end,
                FeeCharge.reversed_at.is_(None),
            )
        )
        or 0
    )


# PROVISIONAL (P-189-1): how many days ahead the last day may be that staff give for a bill. Named
# by the founder. A bill is due after 14 days: a month more is long enough to earn it, and short
# enough that nobody forgets it.
MORE_TIME_AT_MOST = 30


def more_time_days(bill: SellerBill, now: datetime) -> tuple[date, date]:
    """The first and the last day that staff may give for this bill now (D-189): after today and after
    the day on which it is due. When the first is after the last, there is none."""
    today = now.astimezone(ADDIS_ABABA).date()
    due = bill.pay_by.astimezone(ADDIS_ABABA).date() if bill.pay_by is not None else today
    return max(today, due) + timedelta(days=1), today + timedelta(days=MORE_TIME_AT_MOST)


def to_pay(db: Session, seller_id: uuid.UUID) -> tuple[int, int, datetime | None]:
    """The bills the shop has to pay: how many, how much is left of them
    together, and the day the first of them is due."""
    count, total, due_at = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(SellerBill.total_santim - SellerBill.came_santim), 0),
            # Not the day of one whose payment staff look at, while another waits.
            func.coalesce(func.min(pay_by()).filter(~claim_waits()), func.min(pay_by())),
        ).where(SellerBill.seller_id == seller_id, *unpaid())
    ).one()  # fmt: skip
    return int(count), int(total), due_at


def time_given_until(db: Session, seller_id: uuid.UUID, due_at: datetime | None) -> date | None:
    """The last day of the time that staff gave (D-189), where the shop's first bill is due then: it
    is not too late before that day is over."""
    given = select(SellerBill.id).where(
        SellerBill.seller_id == seller_id, *unpaid(), SellerBill.more_time_at == due_at
    )
    if due_at is None or db.scalar(given.limit(1)) is None:
        return None
    return due_at.astimezone(ADDIS_ABABA).date()


def said_paid(db: Session, seller_id: uuid.UUID) -> int:
    """Of the bills to pay, how many the shop says it has paid, and staff have not looked yet."""
    return int(
        db.scalar(
            select(func.count())
            .select_from(SellerBill)
            .where(SellerBill.seller_id == seller_id, *unpaid(), claim_waits())
        )
        or 0
    )


def founding_free_until(db: Session, seller_id: uuid.UUID) -> datetime | None:
    """When the shop's free founding months end (or ended), if it has them."""
    rule = founding.founding_rule(db, seller_id)
    return rule.valid_to if rule is not None else None


def payment_details(db: Session) -> str | None:
    """Where shops pay MarkX: the founder's setting, a line for each way to pay (D-200), empty until
    filled."""
    value = settings_store.get_setting(db, "billing.markx_payment_details")
    lines = [line.strip() for line in str(value).splitlines()]
    return "\n".join(line for line in lines if line) or None


def owned_shops(user_id: uuid.UUID) -> Select[uuid.UUID]:
    """Every shop this person opened, closed ones too."""
    return select(SellerMember.seller_id).where(
        SellerMember.user_id == user_id, SellerMember.role == SellerRole.OWNER
    )


def unpaid() -> list[ColumnElement[bool]]:
    """A bill the shop was sent and has not paid. A draft is not one: the
    shop does not know of it yet."""
    return [SellerBill.status == BillStatus.SENT, SellerBill.total_santim > 0]


@dataclass(frozen=True, slots=True)
class Owed:
    """What a person's shops owe MarkX on balance (D-131)."""

    # To be paid, each in full.
    bills: list[SellerBill]
    # What MarkX owes them besides: fees taken back that are on no later bill, and what they paid
    # too much.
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
            .where(SellerBill.seller_id.in_(owned_shops(user_id)), *unpaid())
            .order_by(SellerBill.month, SellerBill.id)
        )
    )
    if not bills:
        return Owed([], 0)
    credit = sum(credit_of(db, shop, now) for shop in db.scalars(owned_shops(user_id)))
    to_pay = []
    for bill in bills:
        if bill.left_santim <= credit:
            credit -= bill.left_santim
        else:
            to_pay.append(bill)
    return Owed(to_pay, credit)


def owes(db: Session, user_id: uuid.UUID) -> bool:
    return bool(owed_by(db, user_id, datetime.now(UTC)).bills)


def credit_of(db: Session, seller_id: uuid.UUID, now: datetime) -> int:
    """What MarkX owes a shop: bills that came to less than nothing and are on
    no later bill, fees taken back since the last one, and what it paid too much."""
    carried = select(SellerBillLine.from_bill_id).where(SellerBillLine.kind == BillLineKind.CREDIT)
    below = db.scalar(
        select(func.coalesce(func.sum(SellerBill.total_santim), 0)).where(
            SellerBill.seller_id == seller_id,
            SellerBill.total_santim < 0,
            SellerBill.id.not_in(carried),
        )
    )
    waits = sum(over for _, over in paid_too_much(db, seller_id))
    return -int(below or 0) + max(0, -not_billed_yet(db, seller_id, now)) + waits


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


def draft_waits(db: Session, seller_id: uuid.UUID) -> bool:
    """A bill of this shop is made and MarkX has not sent it yet."""
    return bool(
        db.scalar(
            select(SellerBill.id)
            .where(
                SellerBill.seller_id == seller_id,
                SellerBill.status == BillStatus.DRAFT,
                SellerBill.total_santim > 0,
            )
            .limit(1)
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
    db: Session, *, status: str | None, month: date | None, number: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:  # fmt: skip
    """First those whose shop says that it has paid, whoever has waited longest first (D-175);
    then the newest months. `number`: the one with it, as somebody typed it."""
    waits_since = (
        select(BillClaim.created_at)
        .where(
            BillClaim.bill_id == SellerBill.id,
            BillClaim.answered_at.is_(None),
            BillClaim.replaced_at.is_(None),
        )
        .correlate(SellerBill)
        .scalar_subquery()
    )
    query = select(SellerBill).order_by(
        waits_since.asc().nulls_last(), SellerBill.month.desc(), SellerBill.created_at.desc(),
        SellerBill.id.desc(),
    )  # fmt: skip
    if status == TOLD:
        query = query.where(claim_waits())
    elif status is not None:
        if status not in {s.value for s in BillStatus}:
            raise ValidationFailed("bill_status", "Unknown bill status.")
        query = query.where(SellerBill.status == status)
    if month is not None:
        query = query.where(SellerBill.month == month.replace(day=1))
    if number is not None:
        query = query.where(SellerBill.number == re.sub(r"\D", "", plain_digits(number)))
    return bills_out(db, list(db.scalars(query.limit(limit))))


def drafts(
    db: Session, month: date | None, reader: uuid.UUID | None
) -> tuple[list[dict[str, Any]], list[date]]:
    """The drafts of one month, by the names of their shops, with what each asks for once it is sent
    (D-193): what the shop paid too much before comes off it. Without a month, those of the oldest that
    has any. And every month that has some. `own`: of a shop of the reader, who does not send it."""
    draft = SellerBill.status == BillStatus.DRAFT
    months = list(
        db.scalars(select(SellerBill.month).where(draft).distinct().order_by(SellerBill.month))
    )
    month = month.replace(day=1) if month is not None else (months[0] if months else None)
    if month is None:
        return [], months
    carried = (
        select(func.coalesce(func.sum(BillCarried.amount_santim), 0))
        .where(BillCarried.payment_id == BillPayment.id)
        .correlate(BillPayment)
        .scalar_subquery()
    )
    over = BillPayment.amount_santim - BillPayment.for_bill_santim - carried
    paid_for = aliased(SellerBill)
    too_much = (
        select(paid_for.seller_id, func.sum(over).label("waits"))
        .join(BillPayment, BillPayment.bill_id == paid_for.id)
        .where(over > 0)
        .group_by(paid_for.seller_id)
        .subquery()
    )
    theirs = exists().where(
        SellerMember.seller_id == SellerBill.seller_id,
        SellerMember.user_id == reader,
        SellerMember.is_active,
    )
    rows = db.execute(
        select(SellerBill, Seller.trade_name, func.coalesce(too_much.c.waits, 0), theirs)
        .join(Seller, Seller.id == SellerBill.seller_id)
        .outerjoin(too_much, too_much.c.seller_id == SellerBill.seller_id)
        .where(draft, SellerBill.month == month)
        .order_by(Seller.trade_name, SellerBill.id)
    ).all()
    return [
        {
            "id": bill.id,
            "number": bill.number,
            "shop_name": shop,
            "month": bill.month,
            "total_santim": bill.total_santim,
            "asks_santim": max(bill.total_santim, 0) - min(int(waits), max(bill.total_santim, 0)),
            "own": own,
        }
        for bill, shop, waits, own in rows
    ], months


def counted_already(db: Session, reference: str) -> list[dict[str, Any]]:
    """Payments with this reference that are written down, of whichever shop: for staff alone."""
    rows = db.execute(
        select(BillPayment, SellerBill.number, Seller.trade_name)
        .join(SellerBill, SellerBill.id == BillPayment.bill_id)
        .join(Seller, Seller.id == SellerBill.seller_id)
        .where(
            func.upper(func.regexp_replace(BillPayment.reference, r"\s", "", "g"))
            == re.sub(r"\s", "", reference).upper()
        )
        .order_by(BillPayment.id)
        .limit(5)
    ).all()
    return [
        {
            "number": number, "shop_name": shop, "amount_santim": payment.amount_santim,
            "at": payment.created_at,
        }
        for payment, number, shop in rows
    ]  # fmt: skip


def staff_bill(db: Session, bill_id: uuid.UUID, now: datetime) -> dict[str, Any]:
    bill = db.get(SellerBill, bill_id)
    if bill is None:
        raise NotFound("bill_not_found", "That bill was not found.")
    # What the shop paid too much before comes off this one when it is sent.
    comes_off = (
        min(sum(over for _, over in paid_too_much(db, bill.seller_id)), max(bill.total_santim, 0))
        if bill.status == BillStatus.DRAFT
        else 0
    )
    out = bill_out(db, bill, with_lines=True)
    counted = counted_already(db, out["claim"]["reference"]) if out["claim"] else []
    first, last = more_time_days(bill, now)
    asks = bill.status == BillStatus.SENT and bill.total_santim > 0 and first <= last
    return {
        **out, "comes_off_santim": comes_off, "reference_counted": counted,
        "more_time_first": first if asks else None, "more_time_last": last if asks else None,
    }  # fmt: skip


def shop_bills(db: Session, seller_id: uuid.UUID) -> list[dict[str, Any]]:
    """A shop sees its bills once staff sent them; never a draft."""
    bills = db.scalars(
        select(SellerBill)
        .where(SellerBill.seller_id == seller_id, SellerBill.status != BillStatus.DRAFT)
        .order_by(SellerBill.month.desc())
    )
    return bills_out(db, list(bills))


def shop_bill(db: Session, seller_id: uuid.UUID, bill_id: uuid.UUID) -> dict[str, Any]:
    bill = db.get(SellerBill, bill_id)
    if bill is None or bill.seller_id != seller_id or bill.status == BillStatus.DRAFT:
        # Another shop's bill, or a draft, looks exactly like none.
        raise NotFound("bill_not_found", "That bill was not found.")
    return bill_out(db, bill, with_lines=True)
