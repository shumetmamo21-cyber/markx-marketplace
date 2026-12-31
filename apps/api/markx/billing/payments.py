"""A shop pays its bill (D-175, the founder's request for the night of 27 December 2026).

* **"I have paid".** Whoever may see the shop's bills says on which day, how, how much and with which
  reference (`say_paid`). It is the shop's word and pays nothing. It is corrected until staff have
  looked. Meanwhile the bill neither reminds nor pauses, and a pause that it caused is lifted; not
  once staff have found nothing twice (PROVISIONAL P-175-1).
* **Staff answer** what they found in MarkX's own account (`answer`): all of what the shop said, a
  part of it, or nothing, with a word to the shop. A payment that no shop announced is written down
  as before (`write_down`).
* **A part counts** (`_receive`). The bill is paid once everything has come. The first part gives the
  shop at least `REST_WITHIN` for the rest (PROVISIONAL P-175-2), once for each bill: a later part
  counts as money, gives no new days and lifts no pause (D-189).
* **More time** (`give_more_time`, D-189). Staff give it for one bill, until a day, with a word that the
  shop reads. The bill is due on that day, pauses nothing before the morning after, and a pause that it
  caused ends at once.
* **Too much, or twice.** What a payment had more than its bill needed comes off the next bill
  (`_carry_over`): the oldest one that is sent and not paid, or else the next one that staff send.
  It is written down with both, so both sides see where it went.

Every payment is posted to the ledger with its whole amount, once. What only changes from which bill
it is taken posts nothing: the shop owes MarkX the same as before.

The shop is locked first and then its bills (`service.hold_bill`).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, literal, select, text, union_all
from sqlalchemy.orm import Session

from markx.audit.service import Actor, record_by
from markx.billing import service
from markx.billing.models import (
    BillCarried,
    BillClaim,
    BillMoreTime,
    BillPayment,
    BillPaymentMethod,
    BillStatus,
    ClaimAnswer,
    SellerBill,
)
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.errors import AppError, Conflict, NotFound, ValidationFailed
from markx.core.ids import uuid7
from markx.core.money import Money
from markx.orders.deadlines import ADDIS_ABABA
from markx.payments import ledger
from markx.payments.models import AccountKind
from markx.sellers.models import Seller

FEE_RECEIPTS = "markx_fee_receipts"
REFERENCE_MAX_CHARS = 120  # of a payment that staff write down (PROVISIONAL P-116-6)
WORDS_MAX_CHARS = 500  # what staff write to the shop
# PROVISIONAL (P-175-2): how long a shop has for the rest, counted from the answer that a part
# came, once for each bill. Named by the founder.
REST_WITHIN = timedelta(days=3)
# PROVISIONAL (P-189-5): the bill is due, and reminds, at this hour of the last day that staff gave, and
# pauses at this hour of the morning after: the shop has the whole day, and reads both when it is up.
MORNING = time(8)
# PROVISIONAL (P-175-3): after the first "nothing is here" the bill pauses nothing for so long, so
# that a reference which was typed wrongly can be corrected.
AFTER_NOTHING = timedelta(days=1)
# PROVISIONAL (P-175-4): how often one bill takes "I have paid", corrections too.
CLAIMS_PER_BILL_A_DAY = 10
# PROVISIONAL (P-175-5): the most that one payment can be: ETB 10,000,000. A slip of the finger is
# more often larger than smaller.
AT_MOST_SANTIM = 1_000_000_000
# What telebirr's and the banks' own references are made of, as for a digital order (P-132-6).
_REFERENCE = re.compile(r"[A-Z0-9][A-Z0-9/._-]{3,39}")


def _today(now: datetime) -> date:
    return now.astimezone(ADDIS_ABABA).date()


def _moment(db: Session, seller: Seller, now: datetime) -> datetime:
    """The clock was read before the shop's lock was waited for. What is written down now comes after
    all that stands there already, also when somebody else was quicker in the same moment: whether
    money came before or after "nothing is here" is asked of these times (D-189). The caller holds the
    shop."""
    theirs = select(SellerBill.id).where(SellerBill.seller_id == seller.id)
    times = union_all(
        *(
            select(func.max(column).label("at")).where(table.bill_id.in_(theirs))
            for table, column in (
                (BillClaim, func.greatest(BillClaim.created_at, BillClaim.answered_at)),
                (BillPayment, BillPayment.created_at),
                (BillCarried, BillCarried.created_at),
            )
        )
    ).subquery()
    last = db.scalar(select(func.max(times.c.at)))
    return now if last is None or last < now else last + timedelta(microseconds=1)


def _method(method: str) -> str:
    if method not in {m.value for m in BillPaymentMethod}:
        raise ValidationFailed(
            "bill_payment_method",
            "A bill is paid by telebirr or bank transfer.",
            details={"methods": [m.value for m in BillPaymentMethod]},
        )
    return method


def _amount(amount_santim: int) -> int:
    if not 0 < amount_santim <= AT_MOST_SANTIM:
        raise ValidationFailed(
            "bill_payment_amount", "Write how much was paid: more than zero.",
            details={"max_santim": AT_MOST_SANTIM},
        )  # fmt: skip
    return amount_santim


# -- what the shop says --------------------------------------------------------------------------


def say_paid(
    db: Session,
    actor: Actor,
    bill_id: uuid.UUID,
    *,
    seller_id: uuid.UUID | None = None,
    paid_on: date,
    method: str,
    amount_santim: int,
    reference: str,
    stands: str,
    now: datetime,
) -> SellerBill:
    """ "I have paid", or its correction. `stands`: how the bill stood on the page
    (`service.stands`). One that was opened before staff looked, or before what was too much of
    another payment came here, says nothing more: else money that is counted already would be looked
    for and counted once more. `seller_id`: the shop whose
    page it is said on; without it, it is said by whoever opened the shop, which may be closed: its
    bill is to be paid all the same (D-131)."""
    assert actor.user_id is not None
    seller, bill = service.hold_bill(db, bill_id)
    theirs = (
        bill.seller_id == seller_id
        if seller_id is not None
        else _owns(db, actor.user_id, seller.id)
    )
    if not theirs or bill.status == BillStatus.DRAFT:
        # Another shop's bill, or a draft, looks exactly like none.
        raise NotFound("bill_not_found", "That bill was not found.")
    if bill.total_santim <= 0:
        raise Conflict("bill_nothing_to_pay", "This bill has nothing to pay.")
    assert bill.sent_at is not None
    if not _today(bill.sent_at) <= paid_on <= _today(now):
        raise ValidationFailed(
            "bill_payment_day",
            "Choose the day on which you paid: not before the bill was sent, and not after today.",
        )
    cleaned = re.sub(r"\s", "", reference).upper()
    if not _REFERENCE.fullmatch(cleaned):
        raise ValidationFailed(
            "payment_reference_invalid",
            "Write the payment's reference as telebirr or the bank gave it: 4 to 40 letters "
            "and digits.",
        )
    said = (paid_on, _method(method), _amount(amount_santim), cleaned)
    before = _waits(db, bill.id)
    if before is not None and said == (
        before.paid_on, before.method, before.amount_santim, before.reference
    ):  # fmt: skip
        return bill  # the same once more: its answer was lost on the way
    if stands != service.stands(*service.came_and_said(db, bill)):
        raise Conflict(
            "bill_said_changed",
            f"{BRAND} has looked, or somebody else of the shop has said something, since this page was "
            "opened. The page shows how it stands now.",
        )
    now = _moment(db, seller, now)
    today = db.scalar(
        select(func.count())
        .select_from(BillClaim)
        .where(BillClaim.bill_id == bill.id, BillClaim.created_at > now - timedelta(days=1))
    )
    if int(today or 0) >= CLAIMS_PER_BILL_A_DAY:
        raise Conflict(
            "bill_claims_used_up",
            f"This has been said too many times today for one bill. Call {BRAND} support instead.",
        )
    if before is not None:
        before.replaced_at = now
        db.flush()
    db.add(
        BillClaim(
            bill_id=bill.id, said_by_user_id=actor.user_id, paid_on=paid_on, method=said[1],
            amount_santim=amount_santim, reference=cleaned, created_at=now,
        )
    )  # fmt: skip
    db.flush()
    record_by(
        db, actor, "bill.said_paid", "seller_bill", bill.id,
        after={"paid_on": paid_on.isoformat(), "method": method, "amount_santim": amount_santim,
               "reference": cleaned, "corrects": before is not None},
    )  # fmt: skip
    if bill.paused_at is not None and db.scalar(select(service.held_back(bill.id))):
        _lift(db, actor, seller, bill)
    return bill


def _owns(db: Session, user_id: uuid.UUID, seller_id: uuid.UUID) -> bool:
    return bool(db.scalar(select(literal(seller_id).in_(service.owned_shops(user_id)))))


def _waits(db: Session, bill_id: uuid.UUID) -> BillClaim | None:
    """What the shop said last, if staff have not looked yet."""
    return db.scalar(
        select(BillClaim)
        .where(
            BillClaim.bill_id == bill_id,
            BillClaim.answered_at.is_(None),
            BillClaim.replaced_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )


def _lift(db: Session, actor: Actor, seller: Seller, bill: SellerBill) -> None:
    if service.lift_pause(db, actor, seller, bill):
        service.tell_shop(db, bill, "bill.resumed")


# -- what staff send, and find ---------------------------------------------------------------------


def send_bill(db: Session, actor: Actor, bill_id: uuid.UUID, now: datetime) -> SellerBill:
    """A draft, reviewed by staff, goes to the shop with its due day. What the shop paid too much
    before comes off it now. One that asks for money is not sent while nobody has written where
    shops pay MarkX (D-175)."""
    seller, bill = service.hold_bill(db, bill_id)
    service.refuse_own_bill(db, actor, bill, "bill.send")
    if bill.status != BillStatus.DRAFT:
        raise Conflict("bill_not_draft", "This bill was already sent.")
    waits = sum(over for _, over in service.paid_too_much(db, seller.id))
    if bill.total_santim > waits and service.payment_details(db) is None:
        raise Conflict(
            "bill_nowhere_to_pay",
            f"Nobody has written where shops pay {BRAND} yet. Write it in Settings first, then send "
            "the bill.",
        )
    bill.status = BillStatus.SENT.value
    bill.sent_at = now
    bill.sent_by_user_id = actor.user_id
    bill.due_at = now + timedelta(days=settings_store.get_int(db, "billing.due_days"))
    db.flush()
    record_by(
        db, actor, "bill.sent", "seller_bill", bill.id,
        after={"total_santim": bill.total_santim, "due_at": bill.due_at.isoformat()},
    )  # fmt: skip
    _carry_over(db, actor, seller, _moment(db, seller, now))
    service.tell_shop(db, bill, "bill.covered" if bill.status == BillStatus.PAID else "bill.sent")
    return bill


def send_together(
    db: Session, actor: Actor, bills: Sequence[tuple[uuid.UUID, int]], now: datetime
) -> list[tuple[uuid.UUID, str]]:
    """Several drafts, each as `send_bill` sends one: with it goes what staff have read that it asks
    for (D-193). One that is refused, or asks for something else by now, stays a draft and does not hold
    up the others: those come back, each with the reason."""
    read = dict(bills)
    shops = dict(
        db.execute(select(SellerBill.id, SellerBill.seller_id).where(SellerBill.id.in_(read))).all()
    )
    refused: list[tuple[uuid.UUID, str]] = [
        (one, "bill_not_found") for one in read if one not in shops
    ]
    # Always in the order of the shops: two of the staff who send at once never wait for each other.
    for bill_id in sorted(shops, key=lambda one: (shops[one], one)):
        try:
            with db.begin_nested():
                seller, bill = service.hold_bill(db, bill_id)
                waits = sum(over for _, over in service.paid_too_much(db, seller.id))
                asks = max(bill.total_santim, 0)
                if bill.status == BillStatus.DRAFT and asks - min(waits, asks) != read[bill_id]:
                    raise Conflict("bill_asks_changed", "This bill asks for another amount by now.")
                send_bill(db, actor, bill_id, now)
        except AppError as exc:
            refused.append((bill_id, exc.code))
    return refused


def answer(
    db: Session,
    actor: Actor,
    bill_id: uuid.UUID,
    claim_id: uuid.UUID,
    *,
    found: str,
    amount_santim: int | None,
    words: str | None,
    now: datetime,
) -> SellerBill:
    """What staff found of what the shop said: `all` of it, a `part` with its amount, or `nothing`
    with a word to the shop. It answers what staff have read: not a correction that came since."""
    seller, bill = service.hold_bill(db, bill_id)
    service.refuse_own_bill(db, actor, bill, "bill.answer")
    claim = _waits(db, bill.id)
    if claim is None or claim.id != claim_id:
        known = db.get(BillClaim, claim_id)
        if known is None or known.bill_id != bill.id:
            raise NotFound("bill_claim_not_found", "The shop has not said this of the bill.")
        if known.answered_at is not None:
            raise Conflict("bill_claim_answered", "This was answered already.")
        raise Conflict(
            "bill_claim_changed",
            "The shop has corrected what it said since. Look for the new payment first.",
        )
    word = " ".join((words or "").split()) or None
    if word is not None and len(word) > WORDS_MAX_CHARS:
        raise ValidationFailed(
            "bill_answer_words", f"A word to the shop is at most {WORDS_MAX_CHARS} characters."
        )
    if found == ClaimAnswer.NOTHING and (word is None or len(word) < 3):
        raise ValidationFailed(
            "bill_answer_words", "Write a word to the shop: what you looked for, and where."
        )
    if found == ClaimAnswer.PART:
        if amount_santim is None:
            raise ValidationFailed("bill_payment_amount", "Write how much came.")
        amount = _amount(amount_santim)
        if amount == claim.amount_santim:
            found = ClaimAnswer.ALL
    else:
        amount = claim.amount_santim
    now = _moment(db, seller, now)
    claim.answer = ClaimAnswer(found).value
    claim.answered_at = now
    claim.answered_by_user_id = actor.user_id
    claim.answer_words = word
    db.flush()
    record_by(
        db, actor, "bill.answered", "seller_bill", bill.id,
        before={"said_santim": claim.amount_santim, "reference": claim.reference},
        after={"found": claim.answer, "words": word,
               "amount_santim": 0 if found == ClaimAnswer.NOTHING else amount},
    )  # fmt: skip
    if found == ClaimAnswer.NOTHING:
        _nothing_came(db, bill, now)
    else:
        _receive(
            db, actor, seller, bill, amount_santim=amount, method=claim.method,
            reference=claim.reference, paid_on=claim.paid_on, claim=claim, now=now,
        )  # fmt: skip
    return bill


def _nothing_came(db: Session, bill: SellerBill, now: datetime) -> None:
    if bill.status == BillStatus.SENT:
        if not service.found_nothing_too_often(db, bill):
            bill.no_pause_before = max(now + AFTER_NOTHING, bill.no_pause_before or now)
        if bill.pay_by is not None and bill.pay_by <= now:
            bill.told_at = now  # this answer says it: no reminder beside it
        db.flush()
    service.tell_shop(db, bill, "bill.nothing")


def write_down(
    db: Session,
    actor: Actor,
    bill_id: uuid.UUID,
    *,
    method: str,
    reference: str | None,
    amount_santim: int | None = None,
    paid_on: date | None = None,
    seen_santim: int | None = None,
    once_more: bool = False,
    same_reference: bool = False,
    now: datetime,
) -> SellerBill:
    """Staff write down a payment that the shop had not announced: without an amount, all that is
    left. `seen_santim`: what the page says has come for this bill, so that a press that arrives
    twice, or a page that is older than another payment, writes nothing down. `once_more`: a bill
    that is paid was paid again. `same_reference`: they know that this reference stands beside
    another payment already: a transfer for two shops, or its rest."""
    _method(method)
    cleaned = " ".join((reference or "").split()) or None
    if cleaned is not None and len(cleaned) > REFERENCE_MAX_CHARS:
        raise ValidationFailed(
            "bill_payment_reference",
            f"The payment's reference is at most {REFERENCE_MAX_CHARS} characters.",
        )
    seller, bill = service.hold_bill(db, bill_id)
    service.refuse_own_bill(db, actor, bill, "bill.mark_paid")
    if bill.status == BillStatus.DRAFT:
        raise Conflict("bill_not_sent", "Send the bill to the shop before marking it paid.")
    if bill.total_santim <= 0:
        raise Conflict("bill_nothing_to_pay", "This bill has nothing to pay.")
    if bill.status == BillStatus.PAID and not once_more:
        raise Conflict("bill_already_paid", "This bill is already marked paid.")
    if _waits(db, bill.id) is not None:
        raise Conflict(
            "bill_claim_waits", "The shop says that it has paid this bill. Answer that first."
        )
    # Without an amount it is all that is left, which nobody can write down twice.
    unseen = seen_santim is None and (once_more or amount_santim is not None)
    if unseen or (
        seen_santim is not None
        and seen_santim != service.received(service.came_and_said(db, bill)[0])
    ):
        raise Conflict(
            "bill_changed", "Another payment was written down for this bill since. Look again."
        )
    if cleaned is not None and not same_reference:
        # Two who write the same one down for two shops at once come one after the other.
        db.execute(
            text("select pg_advisory_xact_lock(hashtextextended(:key, 0))"),
            {"key": f"bill-payment:{re.sub(r'\s', '', cleaned).upper()}"},
        )
        if service.counted_already(db, cleaned):
            raise Conflict(
                "bill_reference_counted",
                "A payment with this reference is written down already. Look whether this is other "
                "money, or the rest of the same transfer.",
            )
    amount = _amount(bill.left_santim if amount_santim is None else amount_santim)
    if paid_on is not None and paid_on > _today(now):
        raise ValidationFailed("bill_payment_day", "Choose the day of the payment: today at most.")
    _receive(
        db, actor, seller, bill, amount_santim=amount, method=method, reference=cleaned,
        paid_on=paid_on, claim=None, now=_moment(db, seller, now),
    )  # fmt: skip
    return bill


def give_more_time(
    db: Session, actor: Actor, bill_id: uuid.UUID, *, until: date, words: str, now: datetime
) -> SellerBill:
    """Staff give a shop more time for one bill: until a day, with a word that the shop reads (D-189).
    The bill is due on that day and reminds of it once, also when it had before; it pauses nothing
    before the morning after, and a pause that it caused ends now."""
    assert actor.user_id is not None
    seller, bill = service.hold_bill(db, bill_id)
    service.refuse_own_bill(db, actor, bill, "bill.more_time")
    if bill.status == BillStatus.DRAFT:
        raise Conflict("bill_not_sent", "Send the bill to the shop first.")
    if bill.total_santim <= 0:
        raise Conflict("bill_nothing_to_pay", "This bill has nothing to pay.")
    if bill.status == BillStatus.PAID:
        raise Conflict("bill_already_paid", "This bill is already marked paid.")
    word = " ".join(words.split())
    if not 3 <= len(word) <= WORDS_MAX_CHARS:
        raise ValidationFailed(
            "bill_more_time_words",
            f"Write a word to the shop, in 3 to {WORDS_MAX_CHARS} characters: it reads it.",
        )
    assert bill.pay_by is not None, "a bill that was sent has a due day"
    before_this = db.scalar(
        select(BillMoreTime)
        .where(BillMoreTime.bill_id == bill.id)
        .order_by(BillMoreTime.id.desc())
        .limit(1)
    )
    same = before_this is not None and (before_this.until, before_this.words) == (until, word)
    if same and until > _today(now):
        return bill  # once more: its answer was lost on the way
    first, last = service.more_time_days(bill, now)
    if not first <= until <= last:
        raise ValidationFailed(
            "bill_more_time_day",
            "Choose a day after today and after the day on which the bill is due now, and at most "
            f"{service.MORE_TIME_AT_MOST} days from today.",
            details={"first_day": first.isoformat(), "last_day": last.isoformat()},
        )
    before = {"pay_by": bill.pay_by.isoformat(), "paused": bill.paused_at is not None}
    db.add(
        BillMoreTime(
            bill_id=bill.id, until=until, words=word, given_by_user_id=actor.user_id,
            created_at=now,
        )
    )  # fmt: skip
    bill.more_time_at = datetime.combine(until, MORNING, ADDIS_ABABA)
    morning_after = datetime.combine(until + timedelta(days=1), MORNING, ADDIS_ABABA)
    bill.no_pause_before = max(morning_after, bill.no_pause_before or morning_after)
    bill.reminded_at = bill.told_at = None
    db.flush()
    record_by(
        db, actor, "bill.more_time", "seller_bill", bill.id,
        before=before, after={"until": until.isoformat(), "words": word},
    )  # fmt: skip
    goes_on = service.lift_pause(db, actor, seller, bill)
    how = "_open_again" if goes_on else "_still_stopped" if service.is_stopped(seller) else ""
    service.tell_shop(db, bill, f"bill.more_time{how}")
    return bill


# -- what came -------------------------------------------------------------------------------------


def _receive(
    db: Session,
    actor: Actor,
    seller: Seller,
    bill: SellerBill,
    *,
    amount_santim: int,
    method: str,
    reference: str | None,
    paid_on: date | None,
    claim: BillClaim | None,
    now: datetime,
) -> None:
    """Money of the shop is in MarkX's own account: in the ledger, on its bill, and what is too
    much on the next one."""
    payment_id = uuid7()
    posted = ledger.post(
        db,
        idempotency_key=f"bill_payment:{payment_id}",
        kind="bill_payment",
        reference_type="seller_bill",
        reference_id=bill.id,
        description=f"Bill {bill.number} for {bill.month:%Y-%m} paid by {method}",
        debits=[(ledger.account(db, FEE_RECEIPTS, kind=AccountKind.ASSET,
                                name="Fees received from shops"), Money(amount_santim))],
        credits=[(ledger.seller_receivable(db, bill.seller_id), Money(amount_santim))],
    )  # fmt: skip
    payment = BillPayment(
        id=payment_id, bill_id=bill.id, claim_id=claim.id if claim is not None else None,
        method=method, reference=reference, paid_on=paid_on, amount_santim=amount_santim,
        for_bill_santim=min(amount_santim, bill.left_santim), recorded_by_user_id=actor.user_id,
        ledger_transaction_id=posted.id, created_at=now,
    )  # fmt: skip
    db.add(payment)
    db.flush()
    _count(db, bill, payment, payment.for_bill_santim, actor, now)
    record_by(
        db, actor, "bill.paid" if bill.status == BillStatus.PAID else "bill.part_paid",
        "seller_bill", bill.id,
        after={"total_santim": bill.total_santim, "amount_santim": amount_santim,
               "came_santim": bill.came_santim, "method": method, "reference": reference},
    )  # fmt: skip
    # A part that reached another bill of the shop in this way counts there as any other.
    reached = [bill, *_carry_over(db, actor, seller, now)]
    lifted = []
    for one in reached:
        # The first part gives days for the rest and lifts the pause; a later one is money and
        # nothing else (D-189).
        if one.status == BillStatus.PAID or _rest_is_due(db, one, now):
            lifted.append(service.lift_pause(db, actor, seller, one))
    goes_on = any(lifted)
    for one in reached:
        # One message for the payment and for the shop that is open again (D-187).
        how = "_open_again" if goes_on and one is bill else ""
        if one.status == BillStatus.PAID:
            service.tell_shop(db, one, f"bill.paid{how}")
            continue
        if service.is_stopped(seller):
            others = service.another_stops(db, one)
            how = "_another_stops" if others else "_still_stopped"
        service.tell_shop(db, one, f"bill.part{how}")


def _count(
    db: Session, bill: SellerBill, payment: BillPayment, amount: int, actor: Actor, now: datetime
) -> None:
    """So much more has come of this bill: it is paid once everything has."""
    if amount == 0:
        return
    if amount == bill.left_santim:
        bill.status = BillStatus.PAID.value
        bill.paid_at = now
        bill.paid_method = payment.method
        bill.paid_reference = payment.reference
        bill.paid_by_user_id = actor.user_id
        bill.payment_ledger_transaction_id = payment.ledger_transaction_id
    bill.came_santim += amount
    db.flush()


def _rest_is_due(db: Session, bill: SellerBill, now: datetime) -> bool:
    """A part came. The first one gives at least `REST_WITHIN` for the rest, and no pause before;
    every later one gives no new day (D-189). PROVISIONAL (P-189-4): what came off the bill at the moment
    it was sent is not the first part: the shop had all its days before it then. Returns whether this
    was the first."""
    assert bill.due_at is not None
    assert bill.pay_by is not None
    first = bill.rest_due_at is None
    if first:
        rest = now + REST_WITHIN
        pause_after = timedelta(days=settings_store.get_int(db, "billing.pause_after_days"))
        bill.rest_due_at = max(bill.due_at, rest)
        bill.no_pause_before = max(rest, bill.no_pause_before or rest)
        if max(bill.due_at + pause_after, bill.no_pause_before) <= bill.pay_by:
            # The reminder and the pause would come together: this answer says by when it is due.
            bill.told_at = now
    elif bill.pay_by <= now and bill.reminded_at is None:
        bill.told_at = now  # it is due already, and this answer says it: no reminder beside it
    db.flush()
    return first


def _carry_over(db: Session, actor: Actor, seller: Seller, now: datetime) -> list[SellerBill]:
    """What the shop paid too much comes off its bills that are sent and not paid, the oldest
    first. Returns those that it reached. The caller holds the shop."""
    too_much = service.paid_too_much(db, seller.id)
    if not too_much:
        return []
    waiting = list(
        db.scalars(
            select(SellerBill)
            .where(SellerBill.seller_id == seller.id, *service.unpaid())
            .order_by(SellerBill.month)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    )
    reached: dict[uuid.UUID, SellerBill] = {}
    for payment, over in too_much:
        for bill in waiting:
            amount = min(over, bill.left_santim)
            if amount == 0:
                continue
            db.add(
                BillCarried(
                    payment_id=payment.id, bill_id=bill.id, amount_santim=amount, created_at=now
                )
            )
            db.flush()
            _count(db, bill, payment, amount, actor, now)
            record_by(
                db, actor, "bill.carried_over", "seller_bill", bill.id,
                after={"amount_santim": amount, "from_bill_id": str(payment.bill_id)},
            )  # fmt: skip
            over -= amount
            reached[bill.id] = bill
            if over == 0:
                break
    return list(reached.values())
