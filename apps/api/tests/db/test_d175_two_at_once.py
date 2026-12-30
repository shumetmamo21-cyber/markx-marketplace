"""D-175 under contention: two that change what one shop owes at the same moment. Real threads, real
connections; whoever comes first, no money is counted twice and no word is lost."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.audit.service import Actor
from markx.billing import payments
from markx.billing import service as billing
from markx.billing.models import BillClaim, BillPayment, SellerBill
from markx.core.db import session_scope
from markx.core.errors import AppError
from markx.core.phone import normalize_phone
from markx.orders.deadlines import ADDIS_ABABA
from markx.sellers.models import Seller
from tests.bazaar import A_PHONE, ADMIN, Bazaar
from tests.db.test_fulfilment_contention import _race

FEE = 55_500


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


def _who(db: Session, phone: str, kind: str) -> Actor:
    user_id = db.scalar(select(User.id).where(User.phone == normalize_phone(phone)))
    assert user_id is not None
    return Actor(type=kind, user_id=user_id)


def _bill(db: Session, shop: str, month: date, due: datetime, **more: Any) -> uuid.UUID:
    bill = SellerBill(
        seller_id=uuid.UUID(shop), month=month, status="sent", sales_santim=FEE * 30,
        fees_santim=FEE, reversals_santim=0, credit_santim=0, total_santim=FEE,
        sent_at=due - timedelta(days=14), due_at=due, **more,
    )  # fmt: skip
    db.add(bill)
    db.commit()
    return bill.id


def _says(session: Session, who: Actor, bill: uuid.UUID, reference: str, **more: Any) -> None:
    now = datetime.now(UTC)
    payments.say_paid(
        session, who, bill, paid_on=now.astimezone(ADDIS_ABABA).date(), method="telebirr",
        reference=reference, now=now, **{"amount_santim": FEE, "stands": "0.0.", **more},
    )  # fmt: skip


def test_one_payment_answered_and_corrected_by_many_at_once_counts_once(
    bazaar: Bazaar, db: Session
) -> None:
    now = datetime.now(UTC)
    bill = _bill(db, bazaar.a_id, date(2026, 10, 1), now)
    owner, staff = _who(db, A_PHONE, "user"), _who(db, ADMIN, "staff")
    _says(db, owner, bill, "BFG7H2K1LM")
    db.commit()
    claim = db.scalar(select(BillClaim.id))
    assert claim is not None
    db.rollback()

    def task(index: int) -> str:
        with session_scope() as session:
            if index % 3:
                payments.answer(
                    session, staff, bill, claim, found="all", amount_santim=None, words=None,
                    now=datetime.now(UTC),
                )  # fmt: skip
                return "counted"
            _says(session, owner, bill, f"CORRECTED{index}", stands=f"0.0.{claim}")
            return "corrected"

    results = _race(18, task)
    unexpected = [r for r in results if not isinstance(r, str | AppError)]
    assert not unexpected, unexpected
    # Exactly one of them came first, and every other is told that it has changed.
    first = [r for r in results if isinstance(r, str)]
    assert len(first) == 1, results
    codes = {r.code for r in results if isinstance(r, AppError)}
    assert codes <= {"bill_claim_answered", "bill_claim_changed", "bill_said_changed"}, codes
    paid = db.scalar(select(func.count()).select_from(BillPayment))
    waits = db.scalar(
        select(func.count()).select_from(BillClaim).where(
            BillClaim.answered_at.is_(None), BillClaim.replaced_at.is_(None))
    )  # fmt: skip
    assert (paid, waits) == ((1, 0) if first == ["counted"] else (0, 1))


def test_two_payments_of_one_shop_at_once_reach_the_third_bill_once(
    bazaar: Bazaar, db: Session
) -> None:
    """Both have something too much, and both take it off the same bill: one after the other."""
    now = datetime.now(UTC)
    bills = [_bill(db, bazaar.a_id, date(2026, month, 1), now) for month in (8, 9, 10)]
    staff = _who(db, ADMIN, "staff")
    db.rollback()

    def write(index: int, seen: int) -> str:
        with session_scope() as session:
            payments.write_down(
                session, staff, bills[index], method="telebirr", reference=f"BANK{index}",
                amount_santim=FEE + 20_000, seen_santim=seen, now=datetime.now(UTC),
            )  # fmt: skip
            return "written"

    results = _race(2, lambda index: write(index, 0))
    # What was too much of the first came to the other bill, whose page is older than that now.
    (late,) = [index for index, one in enumerate(results) if one != "written"]
    assert isinstance(results[late], AppError)
    assert results[late].code == "bill_changed"
    assert write(late, 20_000) == "written"
    rows = [db.get(SellerBill, bill, populate_existing=True) for bill in bills]
    came = [row.came_santim for row in rows if row is not None]
    assert came == [FEE, FEE, 40_000]
    assert not billing.paid_too_much(db, uuid.UUID(bazaar.a_id))


def test_one_reference_for_two_shops_at_once_is_written_down_once(
    bazaar: Bazaar, db: Session
) -> None:
    now = datetime.now(UTC)
    bills = [_bill(db, shop, date(2026, 10, 1), now) for shop in (bazaar.a_id, bazaar.b_id)]
    staff = _who(db, ADMIN, "staff")
    db.rollback()

    def task(index: int) -> str:
        with session_scope() as session:
            payments.write_down(
                session, staff, bills[index % 2], method="telebirr", reference="BFG7 H2K1LM",
                now=datetime.now(UTC),
            )  # fmt: skip
            return "written"

    results = _race(8, task)
    assert results.count("written") == 1, results
    codes = {one.code for one in results if isinstance(one, AppError)}
    assert codes <= {"bill_reference_counted", "bill_already_paid"}, codes


def test_the_worker_looks_again_once_it_holds_the_bill(
    bazaar: Bazaar, db: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Between its list and its hand on the bill the shop says that it has paid: no pause comes."""
    now = datetime.now(UTC)
    bill = _bill(
        db, bazaar.a_id, date(2026, 10, 1), now - timedelta(days=20),
        reminded_at=now - timedelta(days=20),
    )  # fmt: skip
    owner = _who(db, A_PHONE, "user")
    db.rollback()
    hold, said = billing._hold_shop, threading.Event()

    def late(session: Session, seller_id: uuid.UUID, *, wait: bool = True) -> Seller | None:
        if not wait and not said.is_set():
            said.set()
            with session_scope() as another:
                _says(another, owner, bill, "BFG7H2K1LM")
        return hold(session, seller_id, wait=wait)

    monkeypatch.setattr(billing, "_hold_shop", late)
    with session_scope() as session:
        assert billing.remind_and_pause(session, now) == 0
    assert said.is_set()
    assert (
        db.scalar(select(Seller.bill_paused_at).where(Seller.id == uuid.UUID(bazaar.a_id))) is None
    )
