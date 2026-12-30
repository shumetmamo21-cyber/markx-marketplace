"""D-189, point 4: what happens in the same moment. Real threads and real connections, both orders of
arrival. However it falls out, every fee and every fee taken back is on exactly one bill or still open,
the bills and the ledger agree, no payment counts twice, a shop is stopped only while an unpaid bill
stops it, and no message says something that is not so."""

from __future__ import annotations

import random
import threading
import time
import uuid
from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from itertools import permutations
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from markx.audit.service import Actor
from markx.billing import payments
from markx.billing import service as billing
from markx.billing.models import (
    BillCarried,
    BillClaim,
    BillPayment,
    SellerBill,
    SellerBillLine,
)
from markx.core.db import session_scope
from markx.core.errors import AppError
from markx.notifications.models import Notification
from markx.ops import checks
from markx.orders import service as orders
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import ActorType, SellerOrder
from markx.payments.models import FeeCharge
from markx.sellers.models import Seller
from tests.api.test_d116_fees_and_bills import _migration, _receivable
from tests.bazaar import A_PHONE, ADMIN, Bazaar
from tests.db.test_d175_two_at_once import _bill, _says, _who
from tests.db.test_fulfilment_contention import _race
from tests.factories import add_to_cart, checkout, staff_client
from tests.money import say_where_shops_pay

FEE = 55_500  # 3% of one phone for 18,500 birr
Act = Callable[[Session], Any]
SECOND = timedelta(seconds=1)


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    made = Bazaar(db, stock=60)
    assert _migration().add_founders_rule(db.connection()) is True
    say_where_shops_pay(db)
    db.commit()
    return made


def _in_a_session(act: Act) -> Any:
    try:
        with session_scope() as session:
            result = act(session)
        return "done" if result is None else result
    except AppError as exc:
        return exc


def _overlap(first: Act, second: Act) -> tuple[Any, Any]:
    """`first` has done everything and has not committed yet when `second` begins. It commits once
    `second` waits for it, or has finished without waiting."""
    began, ended = threading.Event(), threading.Event()
    results: dict[str, Any] = {}

    def one() -> None:
        def act(session: Session) -> Any:
            try:
                return first(session)
            finally:
                session.flush()
                began.set()
                _until_it_waits(ended)

        results["first"] = _in_a_session(act)

    def two() -> None:
        assert began.wait(30)
        results["second"] = _in_a_session(second)
        ended.set()

    threads = [threading.Thread(target=one), threading.Thread(target=two)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
        assert not thread.is_alive()
    return results["first"], results["second"]


def _until_it_waits(ended: threading.Event) -> None:
    """Until the other session has finished, or stands before a lock of this one."""
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if ended.wait(0.02):
            return
        with session_scope() as look:
            if look.scalar(text("select count(*) from pg_locks where not granted")):
                return
    raise AssertionError("the second one neither waited nor finished")


# -- what must be so afterwards ----------------------------------------------------------------------


def _the_books_agree(db: Session, shop: str, now: datetime) -> None:
    db.rollback()
    now += SECOND  # what is written down in this very moment is there too
    shop_id = uuid.UUID(shop)
    bills = list(db.scalars(select(SellerBill).where(SellerBill.seller_id == shop_id)))
    carried = set(
        db.scalars(select(SellerBillLine.from_bill_id).where(SellerBillLine.kind == "credit"))
    )
    on_a_bill: Counter[tuple[uuid.UUID, str]] = Counter()
    for bill in bills:
        lines = list(db.scalars(select(SellerBillLine).where(SellerBillLine.bill_id == bill.id)))
        if lines:
            assert sum(line.amount_santim for line in lines) == bill.total_santim
        for line in lines:
            if line.fee_charge_id is not None:
                on_a_bill[line.fee_charge_id, line.kind] += 1
    assert all(count == 1 for count in on_a_bill.values()), on_a_bill
    # What is on no bill is still open, and nothing is lost between the two.
    open_ = 0
    for charge in db.scalars(select(FeeCharge)):
        if not on_a_bill[charge.id, "fee"]:
            open_ += charge.amount_santim
        if charge.reversed_at is not None and not on_a_bill[charge.id, "reversal"]:
            open_ -= charge.amount_santim
        assert charge.reversed_at is not None or not on_a_bill[charge.id, "reversal"]
    assert open_ == billing.not_billed_yet(db, shop_id, now)
    # The ledger: every fee, without those taken back and without what came.
    paid = db.scalar(select(func.coalesce(func.sum(BillPayment.amount_santim), 0)))
    owes = sum(bill.total_santim for bill in bills if bill.id not in carried)
    by_hand = sum(bill.total_santim for bill in bills if not _has_lines(db, bill))
    assert _receivable(db, shop) == owes - by_hand + open_ - int(paid or 0)
    # No payment counts twice, and none is lost.
    came = sum(bill.came_santim for bill in bills)
    for_bills = db.scalar(select(func.coalesce(func.sum(BillPayment.for_bill_santim), 0)))
    moved = db.scalar(select(func.coalesce(func.sum(BillCarried.amount_santim), 0)))
    waits = sum(over for _, over in billing.paid_too_much(db, shop_id))
    assert came == int(for_bills or 0) + int(moved or 0)
    assert int(paid or 0) == came + waits
    said = [one.summary for one in checks.fees_and_ledger(db, now)]
    assert said == []


def _has_lines(db: Session, bill: SellerBill) -> bool:
    lines = (
        select(func.count()).select_from(SellerBillLine).where(SellerBillLine.bill_id == bill.id)
    )
    return bool(db.scalar(lines))


STOPS = {"bill.paused", "bill.paused_nothing_came"}
STAYS = {"bill.part_still_stopped", "bill.part_another_stops", "bill.more_time_still_stopped"}


def _the_shop_is_as_it_was_told(db: Session, shop: str) -> None:
    """Stopped only while an unpaid bill stops it; and the messages, one after the other, say so."""
    db.rollback()
    stopped = db.scalar(select(Seller.bill_paused_at).where(Seller.id == uuid.UUID(shop)))
    why = db.scalar(
        select(func.count()).select_from(SellerBill).where(
            SellerBill.seller_id == uuid.UUID(shop), SellerBill.status == "sent",
            SellerBill.paused_at.is_not(None),
        )
    )  # fmt: skip
    assert (stopped is not None) == bool(why)
    said = False
    for kind in db.scalars(
        select(Notification.template)
        .where(Notification.template.startswith("bill."))
        .order_by(Notification.id)
    ):
        if kind in STOPS:
            said = True
        elif kind == "bill.resumed" or kind.endswith("open_again"):
            assert said, kind  # nothing goes on that was not stopped
            said = False
        elif kind in STAYS:
            assert said, kind
    assert said == (stopped is not None)


# -- a fee is taken back, or a sale completes, while the bill of its month is made or sent ------------


class Sales:
    """Orders of Alpha that were handed over, and what one of MarkX or the worker does with them."""

    def __init__(self, db: Session, bazaar: Bazaar) -> None:
        self.db, self.bazaar, self.shop = db, bazaar, bazaar.a_id
        self.staff = _who(db, ADMIN, "staff")
        self.buyer, self.address = bazaar.buyer()

    def handed_over(self) -> uuid.UUID:
        add_to_cart(self.buyer, self.bazaar.a128["id"])
        placed = checkout(self.buyer, self.address, {"alpha": "shop_collection"}).json()
        part = placed["seller_orders"][0]["id"]
        route = f"/seller/{self.shop}/orders/{part}"
        for step in ("confirm", "ready"):
            assert self.bazaar.a.post(f"{route}/{step}", json={}).status_code == 200
        mine = self.buyer.get(f"/me/orders/{placed['id']}").json()["seller_orders"][0]
        handed = self.bazaar.a.post(f"{route}/handover", json={"code": mine["handover_code"]})
        assert handed.status_code == 200, handed.text
        self.db.rollback()
        return uuid.UUID(part)

    def completes(self, part: uuid.UUID, when: datetime) -> Act:
        def act(session: Session) -> None:
            row = session.scalar(
                select(SellerOrder).where(SellerOrder.id == part).with_for_update(key_share=True)
            )
            assert row is not None
            orders.complete_seller_order(
                session, row, actor_type=ActorType.SYSTEM, actor_user_id=None, now=when
            )

        return act

    def takes_back(self, part: uuid.UUID, when: datetime) -> Act:
        return lambda session: (
            billing.reverse_fee(
                session, self.staff, part, reason="refunded", note="It was given back.", now=when
            )
            and None
        )

    def makes(self, when: datetime) -> Act:
        return lambda session: billing.prepare_monthly_bills(session, when)

    def sends(self, when: datetime) -> Act:
        def act(session: Session) -> str:
            waits = session.scalars(select(SellerBill.id).where(SellerBill.status == "draft"))
            for bill in list(waits):
                payments.send_bill(session, self.staff, bill, when)
            return "sent"

        return act


MONTHS = [date(2027, month, 1) for month in range(1, 13)]


def test_a_fee_and_a_sale_meet_the_bill_of_their_month_that_is_being_made_or_sent(
    bazaar: Bazaar, db: Session
) -> None:
    sales = Sales(db, bazaar)
    for number, (what, how, turned) in enumerate(
        (what, how, turned)
        for what in ("fee", "sale")
        for how in ("made", "sent")
        for turned in (False, True)
    ):
        month = MONTHS[number]
        inside = datetime(month.year, month.month, 20, 12, tzinfo=ADDIS_ABABA)
        after = billing.month_bounds(month)[1] + timedelta(minutes=5)
        stands, meets = sales.handed_over(), sales.handed_over()
        assert _in_a_session(sales.completes(stands, inside)) == "done"
        if what == "fee":
            assert _in_a_session(sales.completes(meets, inside)) == "done"
            act = sales.takes_back(meets, after)
        else:
            # It completed in the last second of the month, and is written down after it.
            act = sales.completes(meets, billing.month_bounds(month)[1] - timedelta(seconds=1))
        if how == "sent":
            assert _in_a_session(sales.makes(after)) == 1
        other = sales.makes(after) if how == "made" else sales.sends(after)
        results = _overlap(*((other, act) if turned else (act, other)))
        assert not [one for one in results if isinstance(one, AppError)], (what, how, results)
        _the_books_agree(db, bazaar.a_id, after)
        bills = select(func.count()).select_from(SellerBill).where(SellerBill.month == month)
        assert db.scalar(bills) == 1
        db.rollback()
    # What missed the bill of its month is on the next one: at the end nothing is open.
    last = billing.month_bounds(MONTHS[8])[1] + timedelta(minutes=5)
    assert _in_a_session(sales.makes(last)) == 1
    assert _in_a_session(sales.sends(last)) == "sent"
    _the_books_agree(db, bazaar.a_id, last)
    assert billing.not_billed_yet(db, uuid.UUID(bazaar.a_id), last + SECOND) == 0
    assert _receivable(db, bazaar.a_id) == 12 * FEE  # sixteen sales, and four fees taken back


def test_many_fees_and_sales_at_once_while_two_make_the_bills_and_one_sends_them(
    bazaar: Bazaar, db: Session
) -> None:
    sales = Sales(db, bazaar)
    dice = random.Random(189)  # noqa: S311
    for number in range(4):
        month = MONTHS[number]
        inside = datetime(month.year, month.month, 20, 12, tzinfo=ADDIS_ABABA)
        end = billing.month_bounds(month)[1]
        parts = [sales.handed_over() for _ in range(6)]
        for part in parts[:3]:
            assert _in_a_session(sales.completes(part, inside)) == "done"
        after = end + timedelta(minutes=5)
        acts = [
            *(sales.takes_back(part, after) for part in parts[:3]),
            # The same fee, taken back by two at once: once.
            sales.takes_back(parts[0], after),
            *(sales.completes(part, end - timedelta(seconds=1)) for part in parts[3:]),
            sales.makes(after), sales.makes(after), sales.sends(after),
        ]  # fmt: skip
        dice.shuffle(acts)
        results = _race(len(acts), lambda index, acts=acts: _in_a_session(acts[index]))
        wrong = [one for one in results if not isinstance(one, str | int | AppError)]
        assert not wrong, wrong
        codes = Counter(one.code for one in results if isinstance(one, AppError))
        assert codes == {"fee_already_reversed": 1}, codes
        _the_books_agree(db, bazaar.a_id, after)
    last = billing.month_bounds(MONTHS[4])[1] + timedelta(minutes=5)
    _in_a_session(sales.makes(last))
    _in_a_session(sales.sends(last))
    _the_books_agree(db, bazaar.a_id, last)
    assert billing.not_billed_yet(db, uuid.UUID(bazaar.a_id), last + SECOND) == 0
    assert _receivable(db, bazaar.a_id) == 4 * 3 * FEE


# -- a payment, more time and the shop's word, while the shop is being paused -------------------------


class Late:
    """A bill of Alpha that is so late that the worker pauses the shop at its next look."""

    def __init__(self, db: Session, bazaar: Bazaar) -> None:
        self.db, self.bazaar = db, bazaar
        self.owner = _who(db, A_PHONE, "user")
        self.one, self.two = _who(db, ADMIN, "staff"), _second(db)
        self.months = iter(date(2020 + n // 12, n % 12 + 1, 1) for n in range(200))

    def begins(self, *, part: bool = False, reminded: bool = True) -> uuid.UUID:
        now = datetime.now(UTC)
        self.db.rollback()
        self.db.execute(text("update sellers set bill_paused_at = null"))
        self.db.execute(text("delete from notifications"))
        due = now - timedelta(days=20)
        bill = _bill(
            self.db, self.bazaar.a_id, next(self.months), due,
            reminded_at=due if reminded else None,
        )  # fmt: skip
        if part:  # a first part, and its days are over
            assert _in_a_session(self.pays(bill, 5_000, 0, "FIRST")) == "written"
            self.db.execute(
                text("update seller_bills set rest_due_at = now() - interval '1 day', "
                     "no_pause_before = now() - interval '1 day' where id = :bill"),
                {"bill": bill},
            )  # fmt: skip
            self.db.execute(text("delete from notifications"))
            self.db.commit()
        return bill

    def pays(self, bill: uuid.UUID, amount: int, seen: int, reference: str, by: Actor | None = None) -> Act:  # fmt: skip
        def act(session: Session) -> str:
            payments.write_down(
                session, by or self.one, bill, method="telebirr",
                reference=f"{reference}{bill.hex[-8:]}", amount_santim=amount, seen_santim=seen,
                now=datetime.now(UTC),
            )  # fmt: skip
            return "written"

        return act

    def works(self, session: Session) -> int:
        return billing.remind_and_pause(session, datetime.now(UTC))

    def says(self, bill: uuid.UUID, reference: str, amount: int = FEE, **more: Any) -> Act:
        def act(session: Session) -> str:
            _says(session, self.owner, bill, reference, amount_santim=amount, **more)
            return "said"

        return act

    def answers(self, bill: uuid.UUID, found: str, by: Actor | None = None, amount: int | None = None) -> Act:  # fmt: skip
        self.db.rollback()
        claim = self.db.scalar(
            select(BillClaim.id).where(
                BillClaim.bill_id == bill, BillClaim.answered_at.is_(None),
                BillClaim.replaced_at.is_(None),
            )
        )  # fmt: skip
        assert claim is not None

        def act(session: Session) -> str:
            payments.answer(
                session, by or self.one, bill, claim, found=found, amount_santim=amount,
                words="Nothing of it." if found == "nothing" else None, now=datetime.now(UTC),
            )  # fmt: skip
            return found

        return act

    def gives_time(self, bill: uuid.UUID) -> Act:
        def act(session: Session) -> str:
            now = datetime.now(UTC)
            until = now.astimezone(ADDIS_ABABA).date() + timedelta(days=5)
            payments.give_more_time(session, self.two, bill, until=until, words="Take it.", now=now)
            return "given"

        return act

    def ends(self) -> None:
        """Whatever the worker had to leave, because somebody held the bill, it does now."""
        _in_a_session(self.works)
        now = datetime.now(UTC)
        _books_of_payments(self.db, self.bazaar.a_id)
        _the_shop_is_as_it_was_told(self.db, self.bazaar.a_id)
        assert _in_a_session(lambda session: billing.remind_and_pause(session, now)) == 0

    def stopped(self) -> bool:
        self.db.rollback()
        return (
            self.db.scalar(
                select(Seller.bill_paused_at).where(Seller.id == uuid.UUID(self.bazaar.a_id))
            )
            is not None
        )

    def row(self, bill: uuid.UUID) -> SellerBill:
        self.db.rollback()
        found = self.db.get(SellerBill, bill, populate_existing=True)
        assert found is not None
        return found


def _second(db: Session) -> Actor:
    staff_client(db, "0911000773")
    return _who(db, "0911000773", "staff")


def _books_of_payments(db: Session, shop: str) -> None:
    """These bills were written by hand: they have no sales, only what came of them."""
    db.rollback()
    came = db.scalar(select(func.sum(SellerBill.came_santim)))
    paid = db.scalar(select(func.coalesce(func.sum(BillPayment.amount_santim), 0)))
    waits = sum(over for _, over in billing.paid_too_much(db, uuid.UUID(shop)))
    assert int(paid or 0) == int(came or 0) + waits
    assert _receivable(db, shop) == -int(paid or 0)
    assert not [
        one for one in checks.fees_and_ledger(db, datetime.now(UTC)) if "bill" in one.summary
    ]


@pytest.mark.parametrize("turned", [False, True])
def test_a_payment_and_more_time_while_the_shop_is_being_paused(
    bazaar: Bazaar, db: Session, turned: bool
) -> None:
    late = Late(db, bazaar)
    for reminded in (True, False):
        for kind, part, stops in (
            ("all", False, False), ("all", True, False), ("first", False, False),
            ("later", True, True), ("time", False, False), ("time", True, False),
            ("word", False, False), ("word", True, False),
        ):  # fmt: skip
            bill = late.begins(part=part, reminded=reminded)
            seen = 5_000 if part else 0
            act = {
                "all": late.pays(bill, FEE - seen, seen, "ALL"),
                "first": late.pays(bill, 7_000, seen, "PART"),
                "later": late.pays(bill, 7_000, seen, "PART"),
                "time": late.gives_time(bill),
                "word": late.says(
                    bill, f"WORD{bill.hex[-8:].upper()}", FEE - seen, stands=f"{seen}.0."
                ),
            }[kind]
            results = _overlap(*((late.works, act) if turned else (act, late.works)))
            assert not [one for one in results if isinstance(one, AppError)], (kind, results)
            late.ends()
            assert late.stopped() == stops, (kind, part, turned, results)
            assert (late.row(bill).status == "paid") == (kind == "all")
            # It is settled before the next one begins.
            if kind == "word":
                assert _in_a_session(late.answers(bill, "all")) == "all"
            _settle(late, bill)


def _settle(late: Late, bill: uuid.UUID) -> None:
    left = late.row(bill).left_santim
    seen = late.row(bill).came_santim
    if left:
        assert _in_a_session(late.pays(bill, left, seen, "REST")) == "written"
    _books_of_payments(late.db, late.bazaar.a_id)
    assert not late.stopped()


def test_two_of_the_staff_answer_the_shop_corrects_and_the_worker_pauses(
    bazaar: Bazaar, db: Session
) -> None:
    """The four of them in every order of arrival, and then all at once."""
    late = Late(db, bazaar)

    def acts(bill: uuid.UUID, stands: str, seen: int) -> dict[str, Act]:
        claim = stands.rpartition(".")[2]
        assert claim
        return {
            "all": late.answers(bill, "all", late.one),
            "nothing": late.answers(bill, "nothing", late.two),
            "corrects": late.says(bill, f"NEW{bill.hex[-8:].upper()}", 9_000, stands=stands),
            "works": late.works,
        }

    def begins(part: bool) -> tuple[uuid.UUID, str, int]:
        bill = late.begins(part=part)
        seen = 5_000 if part else 0
        said = late.says(bill, f"OLD{bill.hex[-8:].upper()}", 8_000, stands=f"{seen}.0.")
        assert _in_a_session(said) == "said"
        db.rollback()
        claim = db.scalar(select(BillClaim.id).where(BillClaim.bill_id == bill))
        return bill, f"{seen}.0.{claim}", seen

    def right(bill: uuid.UUID, results: dict[str, Any], seen: int) -> None:
        told = [who for who in ("all", "nothing", "corrects") if isinstance(results[who], str)]
        assert len(told) == 1, results
        codes = {one.code for one in results.values() if isinstance(one, AppError)}
        assert codes <= {"bill_claim_answered", "bill_claim_changed", "bill_said_changed"}, codes
        late.ends()
        row = late.row(bill)
        assert row.came_santim == seen + (8_000 if told == ["all"] else 0)
        waits = db.scalar(
            select(func.count()).select_from(BillClaim).where(
                BillClaim.bill_id == bill, BillClaim.answered_at.is_(None),
                BillClaim.replaced_at.is_(None),
            )
        )  # fmt: skip
        assert waits == (told == ["corrects"])
        # A later part gives no day: only then the shop is stopped now.
        assert late.stopped() == (told == ["all"] and seen > 0), (told, seen)
        if waits:
            assert _in_a_session(late.answers(bill, "all")) == "all"
        _settle(late, bill)

    for first, second in permutations(("all", "nothing", "corrects", "works"), 2):
        bill, stands, seen = begins(part=(first < second))
        all_ = acts(bill, stands, seen)
        results = dict(zip((first, second), _overlap(all_[first], all_[second]), strict=True))
        for rest in all_.keys() - results.keys():
            results[rest] = _in_a_session(all_[rest])
        right(bill, results, seen)
    dice = random.Random(189)  # noqa: S311
    for turn in range(12):
        bill, stands, seen = begins(part=bool(turn % 2))
        all_ = acts(bill, stands, seen)
        names = list(all_)
        dice.shuffle(names)
        came = _race(4, lambda index, names=names, all_=all_: _in_a_session(all_[names[index]]))
        right(bill, dict(zip(names, came, strict=True)), seen)


def test_everything_at_once_for_one_shop_with_three_late_bills(bazaar: Bazaar, db: Session) -> None:
    """Money for one that is too much reaches the next, while time is given, and the worker looks."""
    late = Late(db, bazaar)
    dice = random.Random(1890)  # noqa: S311
    for _ in range(10):
        bills = [late.begins() for _ in range(3)]
        acts: list[Act] = [
            late.pays(bills[0], FEE + 20_000, 0, "MUCH"),
            late.pays(bills[1], 6_000, 0, "SOME", late.two),
            late.gives_time(bills[2]),
            late.works,
            late.works,
        ]
        dice.shuffle(acts)
        results = _race(len(acts), lambda index, acts=acts: _in_a_session(acts[index]))
        codes = {one.code for one in results if isinstance(one, AppError)}
        # What was too much of the first may have come to the second before its page was sent.
        assert codes <= {"bill_changed"}, codes
        late.ends()
        rows = [late.row(bill) for bill in bills]
        assert rows[0].status == "paid"
        assert rows[1].came_santim == 20_000 + (0 if codes else 6_000)
        # Each of the three has its days: of the first part, or those that staff gave.
        assert not late.stopped()
        for bill in bills[1:]:
            _settle(late, bill)
