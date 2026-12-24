"""Founding shops' free months (D-117; the founder's decision F-34 of 8
December 2026).

Every shop approved during MarkX's founding period pays no fee on sales
completed in its first months after approval, then the normal fee (3%,
D-116). The founding period's last day (`billing.founding_period_ends`,
31 March 2027, Addis Ababa time, PROVISIONAL P-117-1) and the number of
free months (`billing.founding_free_months`, 3) are settings.

* **A version of the fee rules.** At approval a founding shop gets one
  `commission_rules` row of scope `founding`: 0%, no cap, from its approval
  to the end of its free months. Like every rule it is never changed or
  deleted, so a later change of either setting applies to shops approved
  afterwards and no shop's free months ever move (PROVISIONAL P-117-3).
  Shops approved before this existed got theirs from migration 0029,
  counted from their approval.
* **Once.** The free months are given once: not again to a person who opened a
  founding shop before, and not again to the same TIN, whoever applies with it
  (D-131). A shop that closed early does not bring them back.
* **Completion decides.** Placement still copies the marketplace's rule onto
  each line (D-042): it is what a sale completed after the free months pays.
  A sale that completes while its shop's founding rule is in force costs
  nothing, and its fee charge names that rule (`fee_charges.free_rule_id`).
  A fee already charged and a bill already made never change.
* **Seen before accepting, and on every bill.** A shop in its free months
  sees a fee of 0 birr and the day its free months end; bills list each
  free sale (`billing.service`).
"""

from __future__ import annotations

import calendar
import uuid
from datetime import date, datetime, time, timedelta

from sqlalchemy import ColumnElement, or_, select
from sqlalchemy.orm import Session

from markx.core import settings_store
from markx.orders.deadlines import ADDIS_ABABA
from markx.payments.models import CommissionRule, RuleScope
from markx.sellers.models import Seller, SellerMember, SellerRole

# Founding rules are for direct orders, the only kind there is (Protected
# checkout is Release 2, `payments.protected_enabled`).
PAYMENT_KIND = "direct"


def free_until(approved_at: datetime, months: int) -> datetime:
    """The moment a shop's free months end: the end of the day, Addis Ababa
    time, `months` calendar months after its approval day. A day the month
    lacks becomes its last day: approved on 30 November, free through 28
    February (PROVISIONAL P-117-2; migration 0029 counts the same way)."""
    day = approved_at.astimezone(ADDIS_ABABA).date()
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    last_free_day = date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
    return datetime.combine(last_free_day + timedelta(days=1), time.min, ADDIS_ABABA)


def offered(db: Session, at: datetime) -> tuple[int, date] | None:
    """The free months a shop approved at this moment gets, and the last day on which
    one does; None once that day has passed, or while none are given."""
    months = settings_store.get_int(db, "billing.founding_free_months")
    last_day = settings_store.get_date(db, "billing.founding_period_ends")
    if months <= 0 or at.astimezone(ADDIS_ABABA).date() > last_day:
        return None
    return months, last_day


def start_free_months(
    db: Session, seller: Seller, approved_at: datetime, *, by_user_id: uuid.UUID | None
) -> CommissionRule | None:
    """At approval: a shop approved on or before the founding period's last
    day, while free months are given, becomes a founding shop with one
    founding rule. Returns the rule, or None for a shop that pays from day
    one."""
    offer = offered(db, approved_at)
    if offer is None:
        return None
    months, _ = offer
    if founding_rule(db, seller.id) is not None:
        # A shop is approved once; its free months never start again.
        return None
    if had_free_months(db, seller):
        return None
    seller.is_founding = True
    rule = CommissionRule(
        scope=RuleScope.FOUNDING.value,
        payment_kind=PAYMENT_KIND,
        seller_id=seller.id,
        rate_bps=0,
        cap_santim=None,
        valid_from=approved_at,
        valid_to=free_until(approved_at, months),
        created_by_user_id=by_user_id,
    )
    db.add(rule)
    db.flush()
    return rule


def had_free_months(db: Session, seller: Seller) -> bool:
    """Whether the free months were given before, to another shop of the person
    who opened this one or to another shop with its TIN (D-131)."""
    owner = select(SellerMember.user_id).where(
        SellerMember.seller_id == seller.id, SellerMember.role == SellerRole.OWNER
    )
    same_person = select(SellerMember.seller_id).where(
        SellerMember.role == SellerRole.OWNER, SellerMember.user_id.in_(owner)
    )
    earlier: list[ColumnElement[bool]] = [Seller.id.in_(same_person)]
    if seller.tin is not None:
        earlier.append(Seller.tin == seller.tin)
    return (
        db.scalar(
            select(CommissionRule.id)
            .join(Seller, Seller.id == CommissionRule.seller_id)
            .where(
                CommissionRule.scope == RuleScope.FOUNDING,
                Seller.id != seller.id,
                or_(*earlier),
            )
            .limit(1)
        )
        is not None
    )


def founding_rule(db: Session, seller_id: uuid.UUID) -> CommissionRule | None:
    """The shop's founding rule, in force or not, if it has one."""
    return db.scalar(
        select(CommissionRule).where(
            CommissionRule.scope == RuleScope.FOUNDING,
            CommissionRule.seller_id == seller_id,
        )
    )


def free_rule_at(db: Session, seller_id: uuid.UUID, at: datetime) -> CommissionRule | None:
    """The shop's founding rule if its free months cover this moment."""
    return db.scalar(
        select(CommissionRule).where(
            CommissionRule.scope == RuleScope.FOUNDING,
            CommissionRule.payment_kind == PAYMENT_KIND,
            CommissionRule.seller_id == seller_id,
            CommissionRule.valid_from <= at,
            CommissionRule.valid_to > at,
        )
    )
