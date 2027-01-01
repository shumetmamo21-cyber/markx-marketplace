"""How the buyer of a digital product pays the shop, and is not left alone
(D-132, the founder's request of 23 December 2026, part 3).

The shop accepts, the buyer pays it directly, the shop records the payment and
MarkX releases the item (D-115). Around that:

- the shop's owner has written where buyers pay (`sellers.buyer_payments`).
  Without it no digital order can be accepted (PROVISIONAL P-132-1). Accepting
  keeps with the order what its buyer is told, whatever the shop changes later;
- the buyer says "I have paid", with the way of paying and the payment's
  reference, and the shop is told at once. This is the buyer's word: it
  releases nothing. It may be corrected, `CLAIMS_PER_ORDER` times in all
  (PROVISIONAL P-132-3);
- the shop records the payment, or answers "I have not received it";
- from the first "I have paid" on, the order is not cancelled by itself;
- when the buyer does not come back after "I have not received it", the shop may
  end the order itself after `END_UNPAID_AFTER` (PROVISIONAL P-132-8), or one
  false "I have paid" could keep it open, and the shop from closing, for ever.
  Where MarkX was asked for help, staff look first: not before
  `END_REPORTED_AFTER`. The buyer reads from when;
- if the shop is silent for `orders.digital_silence_hours`, or has answered
  that it received nothing, the buyer can report a problem. MarkX staff then
  see the order in their list of problems until it ends, and it no longer
  counts against the buyer's open orders (PROVISIONAL P-132-2 and P-132-4);
- staff can mark that report as looked at, write to both sides (`talk`) and end
  the order with a reason (D-135, `aftercare`). They never record a payment,
  release the item or move money.

Every function here is called with the seller order's row locked, as every
move of a part is (`orders.service`)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import and_, exists, or_, select
from sqlalchemy.orm import Session

from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.errors import Conflict, ValidationFailed
from markx.orders.models import (
    ClaimAnswer,
    DigitalPayment,
    PaymentClaim,
    SellerOrder,
    SellerOrderStatus,
)
from markx.sellers import buyer_payments
from markx.sellers.models import BuyerPaymentAccount, Seller, SellerStatus

CLAIMS_PER_ORDER = 5  # PROVISIONAL P-132-3
END_UNPAID_AFTER = timedelta(days=7)  # PROVISIONAL P-132-8
END_REPORTED_AFTER = timedelta(days=30)  # PROVISIONAL P-132-8
# PROVISIONAL (P-135-3, D-135): a report that staff have looked at comes back to
# the top of their list, and to the watch, after this time.
#   The engineer's guess; THE FOUNDER MUST CONFIRM OR CHANGE IT BEFORE MARKX
#   GOES LIVE.
LOOK_AGAIN_AFTER = timedelta(days=7)
# PROVISIONAL (P-135-4, D-135): how long both sides can still answer after staff
# ended the order.
ANSWER_AFTER_END = timedelta(days=7)
# The letters, digits and signs that telebirr's and the banks' own references
# are made of; nothing that could be a sentence or a link.
_REFERENCE = re.compile(r"[A-Za-z0-9][A-Za-z0-9/._-]{3,39}")


def keep_where_to_pay(db: Session, seller: Seller, seller_order: SellerOrder) -> None:
    """The shop accepts a digital part: its buyer is told where to pay, and
    the order keeps it."""
    account = buyer_payments.current(db, seller)
    if account is None:
        raise Conflict(
            "where_to_pay_missing",
            "The shop's owner must first write where buyers pay, in the Seller centre.",
        )
    db.add(DigitalPayment(seller_order_id=seller_order.id, account_id=account.id))
    db.flush()


def claimed() -> Any:
    """The buyer has said "I have paid": a condition on `SellerOrder`."""
    return exists().where(PaymentClaim.seller_order_id == SellerOrder.id).correlate(SellerOrder)


def waiting_for_staff() -> Any:
    """The buyer asked MarkX for help, and the part still waits for the shop:
    a condition on `SellerOrder`."""
    return and_(
        SellerOrder.status == SellerOrderStatus.CONFIRMED,
        SellerOrder.paid_at.is_(None),
        exists()
        .where(
            DigitalPayment.seller_order_id == SellerOrder.id,
            DigitalPayment.problem_reported_at.is_not(None),
        )
        # Also inside a query that reads those rows itself.
        .correlate(SellerOrder),
    )


def due(reported_at: datetime, looked_at: datetime | None, decide: timedelta) -> datetime:
    """By when staff look at a report: within their usual time, and once they
    have looked, again later."""
    return reported_at + decide if looked_at is None else looked_at + LOOK_AGAIN_AFTER


def overdue(now: datetime, decide: timedelta) -> Any:
    """The same as a condition on `DigitalPayment`."""
    return or_(
        and_(DigitalPayment.looked_at.is_(None), DigitalPayment.problem_reported_at < now - decide),
        DigitalPayment.looked_at < now - LOOK_AGAIN_AFTER,
    )


def ended_by_staff_lately(now: datetime) -> Any:
    """Staff ended the order, and both sides can still answer: a condition on
    `SellerOrder`."""
    return (
        exists()
        .where(
            DigitalPayment.seller_order_id == SellerOrder.id,
            DigitalPayment.ended_by_staff_at > now - ANSWER_AFTER_END,
        )
        .correlate(SellerOrder)
    )


def look_at(db: Session, seller_order: SellerOrder, *, user_id: uuid.UUID, now: datetime) -> bool:
    """Staff have looked at the buyer's report. False: they had already."""
    payment = _reported(db, seller_order)
    if payment.looked_at is not None and now < payment.looked_at + LOOK_AGAIN_AFTER:
        return False
    payment.looked_at = now
    payment.looked_by_user_id = user_id
    db.flush()
    return True


def _reported(db: Session, seller_order: SellerOrder) -> DigitalPayment:
    """The payment of a part whose buyer asked MarkX for help and that still
    waits for the shop."""
    _refuse_unless_waiting(seller_order)
    payment = db.get(DigitalPayment, seller_order.id, populate_existing=True)
    if payment is None or payment.problem_reported_at is None:
        raise Conflict(
            "payment_not_reported", f"The buyer has not asked {BRAND} for help with this order."
        )
    return payment


def ended_by_staff(db: Session, seller_order: SellerOrder, *, now: datetime) -> None:
    """Called before the part moves: staff end only what was reported."""
    _reported(db, seller_order).ended_by_staff_at = now
    db.flush()


def claims_of(db: Session, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, list[PaymentClaim]]:
    found: dict[uuid.UUID, list[PaymentClaim]] = {}
    for claim in db.scalars(
        select(PaymentClaim)
        .where(PaymentClaim.seller_order_id.in_(list(ids)))
        .order_by(PaymentClaim.claimed_at, PaymentClaim.id)
    ):
        found.setdefault(claim.seller_order_id, []).append(claim)
    return found


def _refuse_unless_waiting(seller_order: SellerOrder) -> None:
    if seller_order.status != SellerOrderStatus.CONFIRMED or seller_order.paid_at is not None:
        raise Conflict(
            "order_not_awaiting_payment", "This order is not waiting for a payment any more."
        )


def claim(
    db: Session, seller_order: SellerOrder, *, method: str, reference: str, now: datetime
) -> bool:
    """ "I have paid", or its correction. False: exactly this was said last and
    is still unanswered (the answer was lost and it came again)."""
    _refuse_unless_waiting(seller_order)
    reference = re.sub(r"\s", "", reference).upper()
    if not _REFERENCE.fullmatch(reference):
        raise ValidationFailed(
            "payment_reference_invalid",
            "Write the payment's reference as telebirr or the bank gave it: 4 to 40 letters "
            "and digits.",
        )
    if db.get(DigitalPayment, seller_order.id) is None:
        db.add(DigitalPayment(seller_order_id=seller_order.id))
        db.flush()
    said = claims_of(db, [seller_order.id]).get(seller_order.id, [])
    if (
        said
        and said[-1].answer is None
        and (said[-1].method, said[-1].reference) == (method, reference)
    ):
        return False
    if len(said) >= CLAIMS_PER_ORDER:
        raise Conflict(
            "payment_claims_used_up",
            "This has been said too many times for one order. Report a problem instead.",
        )
    db.add(
        PaymentClaim(
            seller_order_id=seller_order.id, method=method, reference=reference, claimed_at=now
        )
    )
    db.flush()
    return True


def not_received(
    db: Session,
    seller_order: SellerOrder,
    *,
    claim_id: uuid.UUID,
    user_id: uuid.UUID,
    now: datetime,
) -> bool:
    """The shop looked, and the money of this very claim is not there. False:
    it said so already (the answer was lost and it came again). A claim the
    shop has not read yet is never answered in its place."""
    _refuse_unless_waiting(seller_order)
    said = claims_of(db, [seller_order.id]).get(seller_order.id, [])
    if not said or (said[-1].id == claim_id and said[-1].answer is not None):
        if said:
            return False
        raise Conflict("nothing_to_answer", "The buyer has not said anything new about a payment.")
    if said[-1].id != claim_id:
        raise Conflict(
            "payment_claim_changed",
            "The buyer has corrected the payment's reference since. Look for the new one first.",
        )
    said[-1].answer = ClaimAnswer.NOT_RECEIVED.value
    said[-1].answered_at = now
    said[-1].answered_by_user_id = user_id
    db.flush()
    return True


def end_opens(claims: list[PaymentClaim], reported_at: datetime | None) -> datetime | None:
    """From when the shop may end the order: `END_UNPAID_AFTER` after it
    answered the buyer's last word with "I have not received it", and where the
    buyer asked MarkX for help not before staff have had `END_REPORTED_AFTER`
    to look."""
    if not claims or claims[-1].answered_at is None:
        return None
    opens = claims[-1].answered_at + END_UNPAID_AFTER
    return opens if reported_at is None else max(opens, reported_at + END_REPORTED_AFTER)


def check_may_end(db: Session, seller_order: SellerOrder, *, now: datetime) -> None:
    _refuse_unless_waiting(seller_order)
    payment = db.get(DigitalPayment, seller_order.id)
    reported_at = payment.problem_reported_at if payment is not None else None
    opens = end_opens(claims_of(db, [seller_order.id]).get(seller_order.id, []), reported_at)
    if opens is not None and now >= opens:
        return
    if reported_at is not None:
        raise Conflict(
            "payment_problem_with_markx",
            f"The buyer asked {BRAND} for help with this order. {BRAND} staff look at it first.",
        )
    raise Conflict(
        "order_not_yet_endable",
        "Give the buyer time to answer first; the order's page says from when you can end it.",
    )


def _silence(db: Session) -> timedelta:
    return timedelta(hours=settings_store.get_int(db, "orders.digital_silence_hours"))


def problem_opens(claims: list[PaymentClaim], silence: timedelta) -> datetime | None:
    """From when the buyer may report a problem: once the shop has answered
    that it received nothing, or once it has been silent for the set hours
    since the buyer first said so. A correction does not start them again."""
    if not claims:
        return None
    answers = [claim.answered_at for claim in claims if claim.answered_at is not None]
    return min([claims[0].claimed_at + silence, *answers])


def report(db: Session, seller_order: SellerOrder, *, words: str, now: datetime) -> bool:
    """The buyer asks MarkX for help. False: it was reported before, and this
    is the same report again after a lost answer."""
    _refuse_unless_waiting(seller_order)
    said = claims_of(db, [seller_order.id]).get(seller_order.id, [])
    opens = problem_opens(said, _silence(db))
    if opens is None or now < opens:
        raise Conflict(
            "payment_problem_too_early",
            "Give the shop time to answer first; then you can report a problem here.",
        )
    payment = db.get(DigitalPayment, seller_order.id)
    assert payment is not None, "whatever was claimed has its row"
    if payment.problem_reported_at is not None:
        if payment.problem_text == words:
            return False
        raise Conflict("payment_problem_reported", "You have reported this problem already.")
    payment.problem_reported_at = now
    payment.problem_text = words
    db.flush()
    return True


class Reader(StrEnum):
    BUYER = "buyer"  # the signed-in buyer, on their own order's page
    SHOP = "shop"
    STAFF = "staff"


def views(
    db: Session, parts: Iterable[SellerOrder], *, now: datetime, reader: Reader
) -> dict[uuid.UUID, dict[str, Any]]:
    """What a page shows of it, by part. The whole number only to the buyer,
    and not once the order was cancelled; the shop and staff see its last four
    digits. What the buyer wrote to MarkX is not for the shop.

    `hold_back`: why the buyer should not pay to it now. MarkX has suspended the
    shop; or the shop has written another place since, perhaps because this one
    was wrong: it stays with the order as what the buyer was told, and the page
    says to ask the shop first."""
    accepted = {part.id: part for part in parts if part.confirmed_at is not None}
    if not accepted:
        return {}
    kept = {
        payment.seller_order_id: (payment, account)
        for payment, account in db.execute(
            select(DigitalPayment, BuyerPaymentAccount)
            .outerjoin(BuyerPaymentAccount, BuyerPaymentAccount.id == DigitalPayment.account_id)
            .where(DigitalPayment.seller_order_id.in_(list(accepted)))
        ).all()
    }
    said, silence = claims_of(db, accepted), _silence(db)
    trading = set(
        db.scalars(
            select(Seller.id).where(
                Seller.id.in_({part.seller_id for part in accepted.values()}),
                Seller.status == SellerStatus.ACTIVE,
            )
        )
    )
    out = {}
    for part in accepted.values():
        # None for a part accepted before D-132: it can still be claimed.
        payment, account = kept.get(part.id, (None, None))
        if account is not None and buyer_payments.is_gone(account):
            account = None
        claims = said.get(part.id, [])
        reported_at = payment.problem_reported_at if payment is not None else None
        waits = part.status == SellerOrderStatus.CONFIRMED and part.paid_at is None
        opens = problem_opens(claims, silence)
        ends = end_opens(claims, reported_at) if waits else None
        hold_back = None
        if waits and part.seller_id not in trading:
            hold_back = "shop_suspended"
        elif waits and account is not None and account.status != "active":
            hold_back = "changed_since"
        whole = (
            reader is Reader.BUYER
            and part.status != SellerOrderStatus.CANCELLED
            and hold_back != "shop_suspended"
        )
        out[part.id] = {
            "hold_back": hold_back,
            "pay_to": None
            if account is None
            else {
                "kind": account.kind,
                "bank_name": account.bank_name,
                "account_name": account.account_name,
                "account_number": buyer_payments.number_of(account) if whole else None,
                "account_last4": account.account_last4,
            },
            "claims": [
                {
                    "id": claim.id,
                    "method": claim.method,
                    "reference": claim.reference,
                    "claimed_at": claim.claimed_at,
                    "answer": claim.answer,
                    "answered_at": claim.answered_at,
                }
                for claim in claims
            ],
            "can_claim": waits and len(claims) < CLAIMS_PER_ORDER,
            "can_answer": waits and bool(claims) and claims[-1].answer is None,
            "can_report_problem": waits
            and reported_at is None
            and opens is not None
            and now >= opens,
            "problem_opens_at": opens if waits and reported_at is None else None,
            "problem_reported_at": reported_at,
            "problem_text": payment.problem_text
            if payment is not None and reader is not Reader.SHOP
            else None,
            "looked_at": payment.looked_at if payment is not None else None,
            "ended_by_staff": payment is not None and payment.ended_by_staff_at is not None,
            # As in `ended_by_staff_lately`.
            "can_answer_staff": payment is not None
            and payment.ended_by_staff_at is not None
            and payment.ended_by_staff_at > now - ANSWER_AFTER_END,
            "answer_staff_days": ANSWER_AFTER_END.days,
            "can_end": ends is not None and now >= ends,
            "end_opens_at": ends,
        }
    return out
