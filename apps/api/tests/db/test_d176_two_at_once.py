"""D-176 under contention: shop, buyer, staff and the clock on one problem at the same moment. Real
threads, real connections: one of them comes first, and the pieces, the money and the fee fit it."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.accounts.models import User
from markx.core.db import session_scope
from markx.core.errors import AppError
from markx.core.phone import normalize_phone
from markx.offers import service as offers
from markx.orders import aftercare, service, settling
from markx.orders.models import SellerOrder
from markx.payments.models import FeeCharge
from markx.sellers.models import Seller, SellerMember
from markx.trust.models import CaseDecision, DisputeCase, Way
from tests.bazaar import A_PHONE, Bazaar, assert_stock_is_consistent, stock
from tests.db.test_dispute_contention import _staff
from tests.db.test_fulfilment_contention import Parcel, _assert_every_move_is_an_arrow, _race


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


class Problem:
    def __init__(self, db: Session, bazaar: Bazaar) -> None:
        self.parcel, self.shop = Parcel(db, bazaar, state="delivered"), bazaar.a_id
        with session_scope() as session:
            service.open_dispute(
                session, self.parcel.buyer_user(session), self.parcel.order_id, self.parcel.so_id,
                problem_type="damaged", description="The screen is cracked.",
            )  # fmt: skip
        db.rollback()

    def offers(self, session: Session, way: Way, **more: Any) -> None:
        member = session.scalar(
            select(SellerMember).join(User, User.id == SellerMember.user_id)
            .where(User.phone == normalize_phone(A_PHONE))
        )  # fmt: skip
        assert member is not None
        seller = session.get(Seller, member.seller_id)
        assert seller is not None
        settling.shop_answers(session, seller, member, self.parcel.so_id, way=way, **more)

    def answers(self, session: Session, number: int, yes: bool = True) -> None:
        user = self.parcel.buyer_user(session)
        order, part = aftercare.buyers_part(session, user, self.parcel.order_id, self.parcel.so_id)
        settling.buyer_answers(session, order, part, user_id=user.id, yes=yes, offer_number=number)

    def there(self, session: Session) -> None:
        user = self.parcel.buyer_user(session)
        order, part = aftercare.buyers_part(session, user, self.parcel.order_id, self.parcel.so_id)
        settling.buyer_says_whether(session, order, part, user_id=user.id, yes=True)

    def case(self, db: Session) -> DisputeCase:
        db.rollback()
        found = db.scalar(select(DisputeCase))
        assert found is not None
        return found


def _codes(results: list[Any]) -> set[str]:
    unexpected = [r for r in results if not isinstance(r, str | AppError)]
    assert not unexpected, unexpected
    return {r.code for r in results if isinstance(r, AppError)}


def test_a_yes_races_the_shop_that_changes_its_offer(bazaar: Bazaar, db: Session) -> None:
    """The buyer agrees to the offer that they have read, or to none."""
    problem = Problem(db, bazaar)
    with session_scope() as session:
        problem.offers(session, Way.PART_BACK, amount_santim=900_000)

    def task(index: int) -> str:
        with session_scope() as session:
            if index % 2:
                problem.answers(session, 1)
                return "yes"
            problem.offers(session, Way.PART_BACK, amount_santim=100)
            return "less"

    assert _codes(_race(12, task)) <= {"problem_offer_changed", "problem_answer_over"}
    case = problem.case(db)
    if case.settled_by is None:
        assert (case.stage, case.offer_number, case.amount_santim) == ("buyer", 2, 100)
    else:
        assert (case.stage, case.offer_number, case.amount_santim) == ("doing", 1, 900_000)


def test_the_last_piece_is_offered_or_sold_and_never_both(bazaar: Bazaar, db: Session) -> None:
    problem = Problem(db, bazaar)
    offer = uuid.UUID(bazaar.a128["id"])
    on_hand, reserved = stock(db, offer)
    left = on_hand - reserved - 2
    if left:  # the problem is with two of them, and as many are there
        with session_scope() as session:
            assert offers.hold_stock(session, offer, left)

    def task(index: int) -> str:
        with session_scope() as session:
            if index % 2:
                problem.offers(session, Way.ANOTHER_PIECE)
                return "offered"
            return "sold" if offers.hold_stock(session, offer, 1) else "none left"

    results = _race(10, task)
    assert _codes(results) <= {"no_piece_left"}
    # Two pieces: the offer has both, or whoever bought them has.
    assert ("offered" in results, results.count("sold")) in {(True, 0), (False, 2)}, results
    assert stock(db, offer) == (on_hand, on_hand)


def test_the_end_comes_once_whoever_brings_it(bazaar: Bazaar, db: Session) -> None:
    """The buyer's "it is there", the clock and staff at the same moment: one end, one fee."""
    problem = Problem(db, bazaar)
    with session_scope() as session:
        problem.offers(session, Way.PART_BACK, amount_santim=500_000)
        session.flush()
        problem.answers(session, 1)
        case = session.scalar(select(DisputeCase))
        assert case is not None
        now = service._now()
        case.stage, case.said_done_at = "check", now - timedelta(days=4)
        case.asked_again_at = now - timedelta(days=2)
    staff = _staff(db)
    db.rollback()

    def task(index: int) -> str:
        with session_scope() as session:
            if index % 3 == 0:
                problem.there(session)
                return "buyer"
            if index % 3 == 1:
                settling.move_on(session, service._now())
                return "clock"
            service.resolve_dispute(
                session, staff, problem.parcel.so_id, decision=CaseDecision.NO_ACTION, reason="No.",
            )  # fmt: skip
            return "staff"

    codes = _codes(_race(18, task))
    assert codes <= {"problem_already_resolved", "order_not_disputed"}, codes
    case_now = problem.case(db)
    part = db.get(SellerOrder, problem.parcel.so_id)
    assert part is not None
    assert (part.status, case_now.stage) == ("completed", "done")
    charge = db.scalar(select(FeeCharge))
    assert charge is not None
    assert db.scalar(select(func.count()).select_from(FeeCharge)) == 1
    back = 500_000 if case_now.decision == "part_back" else 0
    assert (part.given_back_santim, charge.item_value_santim) == (
        back, part.items_total_santim - back,
    )  # fmt: skip
    _assert_every_move_is_an_arrow(problem.parcel.moves(db))
    assert_stock_is_consistent(db)
