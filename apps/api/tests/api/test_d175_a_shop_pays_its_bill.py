"""D-175: a shop pays its bill. It writes the bill's number beside its payment and says that it has
paid; staff answer what they found; a part counts, and what is too much comes off the next bill.

Every test here fails on the code before D-175."""

from __future__ import annotations

import csv
import io
import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole
from markx.billing import payments
from markx.billing import service as billing
from markx.billing.models import BillCarried, BillClaim, BillPayment, SellerBill
from markx.core import settings_store
from markx.notifications import order_email
from markx.notifications.models import Notification
from markx.ops import checks, waiting
from markx.orders.deadlines import ADDIS_ABABA
from markx.sellers.models import Seller
from markx.telegram_bot import keyboards
from tests.api.test_d116_fees_and_bills import _receivable
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import application_body, invite_seller, join_team, staff_client
from tests.money import WHERE_TO_PAY, say_where_shops_pay

FEE = 55_500  # 3% of 18,500 birr
OCTOBER, NOVEMBER, DECEMBER = date(2026, 10, 1), date(2026, 11, 1), date(2026, 12, 1)


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    made = Bazaar(db)
    say_where_shops_pay(db)
    return made


@pytest.fixture
def finance(db: Session, bazaar: Bazaar) -> ApiClient:
    return staff_client(db, "0911000770", StaffRole.FINANCE)


def _today() -> date:
    return datetime.now(ADDIS_ABABA).date()


def _draft(db: Session, shop: str, month: date = OCTOBER, total: int = FEE) -> str:
    bill = SellerBill(
        seller_id=uuid.UUID(shop), month=month, status="draft", sales_santim=max(total, 0) * 30,
        fees_santim=max(total, 0), reversals_santim=max(-total, 0), credit_santim=0,
        total_santim=total,
    )  # fmt: skip
    db.add(bill)
    db.commit()
    return str(bill.id)


def _sent(finance: ApiClient, db: Session, shop: str, month: date = OCTOBER, total: int = FEE) -> str:  # fmt: skip
    bill = _draft(db, shop, month, total)
    sent = finance.post(f"/admin/bills/{bill}/send")
    assert sent.status_code == 200, sent.text
    return bill


def _say(
    shop: ApiClient, shop_id: str, bill: str, amount: int = FEE, reference: str = "BFG7H2K1LM",
    **more: Any,
) -> Any:  # fmt: skip
    """ "I have paid", from a page of the bill that has just been opened."""
    page = shop.get(f"/seller/{shop_id}/bills/{bill}")
    seen = page.json()["bill"] if page.status_code == 200 else {}
    return shop.post(
        f"/seller/{shop_id}/bills/{bill}/claim",
        json={"paid_on": _today().isoformat(), "method": "telebirr", "amount_santim": amount,
              "reference": reference, "stands": seen.get("stands", ""), **more},
    )  # fmt: skip


def _answer(finance: ApiClient, bill: str, found: str, claim: str | None = None, **more: Any) -> Any:  # fmt: skip
    if claim is None:
        claim = finance.get(f"/admin/bills/{bill}").json()["bill"]["claim"]["id"]
    return finance.post(
        f"/admin/bills/{bill}/answer", json={"claim_id": claim, "found": found, **more}
    )


def _shop_reads(bazaar: Bazaar, bill: str) -> dict[str, Any]:
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/bills/{bill}")
    assert page.status_code == 200, page.text
    return dict(page.json()["bill"])


def _of(db: Session, bill: str) -> SellerBill:
    db.rollback()
    found = db.get(SellerBill, uuid.UUID(bill), populate_existing=True)
    assert found is not None
    return found


def _told(db: Session, template: str) -> int:
    db.rollback()
    return int(
        db.scalar(
            select(func.count()).select_from(Notification).where(Notification.template == template)
        )
        or 0
    )


def _paused(db: Session, shop: str) -> bool:
    db.rollback()
    return db.scalar(select(Seller.bill_paused_at).where(Seller.id == uuid.UUID(shop))) is not None


def _age(db: Session, bill: str, days: int) -> None:
    """The bill was sent so many days ago."""
    ago = timedelta(days=days)
    db.rollback()
    row = _of(db, bill)
    assert row.sent_at is not None
    assert row.due_at is not None
    row.sent_at, row.due_at = row.sent_at - ago, row.due_at - ago
    db.commit()


def _work(db: Session, now: datetime | None = None) -> int:
    db.rollback()
    done = billing.remind_and_pause(db, now or datetime.now(UTC))
    db.commit()
    return done


def _right(number: str) -> bool:
    """The last digit of a bill's number, worked out anew."""
    total = 0
    for place, digit in enumerate(reversed([int(one) for one in number])):
        total += sum(divmod(digit * 2, 10)) if place % 2 else digit
    return total % 10 == 0


# -- 1: the number ----------------------------------------------------------------------------------


def test_every_bill_has_a_number_of_its_own_that_never_changes(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bills = [_draft(db, bazaar.a_id, date(2020 + n // 12, n % 12 + 1, 1)) for n in range(30)]
    numbers = [_of(db, bill).number for bill in bills]
    assert len(set(numbers)) == 30
    assert all(re.fullmatch(r"[1-9][0-9]{5}", number) for number in numbers), numbers
    assert all(_right(number) for number in numbers)
    for number in numbers:
        for place in range(6):
            wrong = str((int(number[place]) + 1) % 10)
            assert not _right(number[:place] + wrong + number[place + 1 :])
    with pytest.raises(DBAPIError, match="never change"):
        db.execute(update(SellerBill).values(number="123455"))
    db.rollback()
    # Staff find a bill by it, however it was typed.
    typed = f" {numbers[3][:3]} {numbers[3][3:]} "
    found = finance.get("/admin/bills", params={"number": typed}).json()["bills"]
    assert [one["id"] for one in found] == [bills[3]]
    # The shop reads it, with how much, until when and where to pay.
    assert finance.post(f"/admin/bills/{bills[3]}/send").status_code == 200
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/bills/{bills[3]}").json()
    assert (page["bill"]["number"], page["bill"]["left_santim"]) == (numbers[3], FEE)
    assert page["bill"]["due_at"] is not None
    assert page["payment_details"] == WHERE_TO_PAY


# -- 2: nothing is asked for before it is known where to pay ------------------------------------------


def test_no_bill_asks_for_money_while_nobody_knows_where_to_pay(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    settings_store.set_setting(db, "billing.markx_payment_details", "  ")
    db.commit()
    asks, free, owed = (
        _draft(db, bazaar.a_id, month, total)
        for month, total in ((OCTOBER, FEE), (NOVEMBER, 0), (DECEMBER, -100))
    )
    refused = finance.post(f"/admin/bills/{asks}/send")
    assert (refused.status_code, error_code(refused)) == (409, "bill_nowhere_to_pay")
    assert (_of(db, asks).status, _told(db, "bill.sent")) == ("draft", 0)
    # One that asks for nothing goes out all the same.
    for bill in (free, owed):
        assert finance.post(f"/admin/bills/{bill}/send").status_code == 200
    say_where_shops_pay(db)
    assert finance.post(f"/admin/bills/{asks}/send").status_code == 200


# -- 3 and 4: "I have paid" ---------------------------------------------------------------------------


def test_the_shop_says_that_it_paid_and_corrects_it_until_staff_have_looked(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    said = _say(bazaar.a, bazaar.a_id, bill, reference=" ft24 012 abcd ")
    assert said.status_code == 200, said.text
    claim = said.json()["bill"]["claim"]
    assert (claim["reference"], claim["amount_santim"], claim["method"], claim["answer"]) == (
        "FT24012ABCD", FEE, "telebirr", None,
    )  # fmt: skip
    # It is the shop's word: nothing is paid by it.
    assert (said.json()["bill"]["status"], said.json()["bill"]["came_santim"]) == ("sent", 0)
    assert _receivable(db, bazaar.a_id) == 0
    # The same press twice is one word; a correction takes the place of the word before.
    again = _say(bazaar.a, bazaar.a_id, bill, reference="FT24012ABCD").json()["bill"]["claim"]
    assert again["id"] == claim["id"]
    better = _say(bazaar.a, bazaar.a_id, bill, 50_000, "FT24012ABCE", method="bank_transfer")
    assert better.json()["bill"]["claim"]["amount_santim"] == 50_000
    assert better.json()["bill"]["claims"] == []
    # What staff read before the correction is answered no more.
    stale = _answer(finance, bill, "all", claim["id"])
    assert (stale.status_code, error_code(stale)) == (409, "bill_claim_changed")
    assert _answer(finance, bill, "all").status_code == 200
    twice = _answer(finance, bill, "all", better.json()["bill"]["claim"]["id"])
    assert (twice.status_code, error_code(twice)) == (409, "bill_claim_answered")
    # What was said is never changed or taken away.
    for statement in (
        "update seller_bill_claims set amount_santim = 1",
        "delete from seller_bill_claims",
        "update seller_bill_payments set amount_santim = 1",
        "delete from seller_bill_payments",
    ):
        with pytest.raises(DBAPIError):
            db.execute(text(statement))
        db.rollback()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"paid_on": "2020-01-01"}, "bill_payment_day"),
        ({"paid_on": (_today() + timedelta(days=1)).isoformat()}, "bill_payment_day"),
        ({"amount_santim": 0}, "validation_failed"),
        ({"amount_santim": -5}, "validation_failed"),
        ({"amount_santim": payments.AT_MOST_SANTIM + 1}, "validation_failed"),
        ({"method": "cash"}, "validation_failed"),
        ({"reference": "abc"}, "payment_reference_invalid"),
        ({"reference": "I paid it yesterday, look!"}, "payment_reference_invalid"),
    ],
)
def test_what_is_not_a_payment_is_not_taken(
    bazaar: Bazaar, db: Session, finance: ApiClient, change: dict[str, Any], code: str
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    body = {"paid_on": _today().isoformat(), "method": "telebirr", "amount_santim": FEE,
            "reference": "BFG7H2K1LM", "stands": "0.0.", **change}  # fmt: skip
    refused = bazaar.a.post(f"/seller/{bazaar.a_id}/bills/{bill}/claim", json=body)
    assert (refused.status_code, error_code(refused)) == (422, code)
    assert db.scalar(select(func.count()).select_from(BillClaim)) == 0


def test_only_whoever_sees_the_bills_says_it_and_only_of_their_own(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill, draft = _sent(finance, db, bazaar.a_id), _draft(db, bazaar.a_id, NOVEMBER)
    nothing = _sent(finance, db, bazaar.a_id, DECEMBER, 0)
    packer = ApiClient()
    packer.sign_in("0911000088")
    join_team(bazaar.a, bazaar.a_id, packer)  # a manager, who does not see the bills (C.3)
    assert _say(packer, bazaar.a_id, bill).status_code == 403
    assert _say(bazaar.b, bazaar.a_id, bill).status_code == 404
    # By a page of their own shop, a bill of another one is none.
    assert error_code(_say(bazaar.b, bazaar.b_id, bill)) == "bill_not_found"
    assert error_code(_say(bazaar.a, bazaar.a_id, draft)) == "bill_not_found"
    assert error_code(_say(bazaar.a, bazaar.a_id, nothing)) == "bill_nothing_to_pay"
    assert ApiClient().post(f"/seller/{bazaar.a_id}/bills/{bill}/claim", json={}).status_code == 401
    # Staff who answer: only with "approve money", and never of their own shop.
    assert _say(bazaar.a, bazaar.a_id, bill).status_code == 200
    claim = finance.get(f"/admin/bills/{bill}").json()["bill"]["claim"]["id"]
    support = staff_client(db, "0911000771", StaffRole.SUPPORT)
    assert _answer(support, bill, "all", claim).status_code == 403
    insider = staff_client(db, "0911000088", StaffRole.SUPER_ADMIN)  # who works in the shop too
    refused = _answer(insider, bill, "all", claim)
    assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest")
    assert _of(db, bill).status == "sent"


def test_while_staff_have_not_looked_the_bill_neither_reminds_nor_pauses(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    assert _say(bazaar.a, bazaar.a_id, bill).status_code == 200
    _age(db, bill, 40)
    assert _work(db) == 0
    assert (_told(db, "bill.overdue"), _told(db, "bill.paused")) == (0, 0)
    page = _shop_reads(bazaar, bill)
    assert (page["claim"]["answer"], page["claim_holds_pause"]) == (None, True)
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["fees"]["said_paid"] == 1


def test_a_pause_is_lifted_when_the_shop_says_that_it_paid_and_comes_back_when_nothing_came_twice(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    _age(db, bill, 22)
    assert _work(db) == 2  # the reminder, and the pause: the worker had rested
    assert _paused(db, bazaar.a_id)
    # Said: the shop sells while staff have not looked.
    assert _say(bazaar.a, bazaar.a_id, bill).status_code == 200
    assert not _paused(db, bazaar.a_id)
    assert _told(db, "bill.resumed") == 1
    assert _work(db) == 0
    # Nothing came: with a word, and a day to correct the reference.
    without = _answer(finance, bill, "nothing")
    assert (without.status_code, error_code(without)) == (422, "bill_answer_words")
    word = "No BFG7H2K1LM in our telebirr on that day."
    assert _answer(finance, bill, "nothing", words=word).status_code == 200
    assert _told(db, "bill.nothing") == 1
    page = _shop_reads(bazaar, bill)
    assert (page["claim"], page["claims"][0]["answer"], page["claims"][0]["answer_words"]) == (
        None, "nothing", word,
    )  # fmt: skip
    assert (page["came_santim"], page["left_santim"]) == (0, FEE)
    assert _work(db) == 0
    assert _work(db, datetime.now(UTC) + payments.AFTER_NOTHING + timedelta(minutes=1)) == 1
    assert _paused(db, bazaar.a_id)
    # Said a second time it holds the pause back once more, and no third time.
    assert _say(bazaar.a, bazaar.a_id, bill, reference="BFG7H2K1LN").status_code == 200
    assert not _paused(db, bazaar.a_id)
    assert _answer(finance, bill, "nothing", words="Nothing again.").status_code == 200
    later = datetime.now(UTC) + payments.AFTER_NOTHING + timedelta(minutes=2)
    assert _work(db, later) == 1
    third = _say(bazaar.a, bazaar.a_id, bill, reference="BFG7H2K1LP")
    assert third.json()["bill"]["claim_holds_pause"] is False
    assert _paused(db, bazaar.a_id)
    # When it did come after all, everything goes on.
    assert _answer(finance, bill, "all").status_code == 200
    assert (_paused(db, bazaar.a_id), _of(db, bill).status) == (False, "paid")
    # The payment and the open shop are one message (D-187).
    assert (_told(db, "bill.resumed"), _told(db, "bill.paid_open_again")) == (2, 1)
    assert _told(db, "bill.paid") == 0


def test_one_bill_takes_so_many_words_a_day(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    for number in range(payments.CLAIMS_PER_BILL_A_DAY):
        assert _say(bazaar.a, bazaar.a_id, bill, reference=f"REF{number:04d}").status_code == 200
    refused = _say(bazaar.a, bazaar.a_id, bill, reference="REF9999")
    assert (refused.status_code, error_code(refused)) == (409, "bill_claims_used_up")


# -- 5: staff see it ----------------------------------------------------------------------------------


def test_staff_see_it_today_in_the_morning_and_first_in_the_list(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    old = _sent(finance, db, bazaar.a_id, OCTOBER)
    new = _sent(finance, db, bazaar.b_id, DECEMBER)
    listed = [one["id"] for one in finance.get("/admin/bills").json()["bills"]]
    assert listed == [new, old]
    assert _say(bazaar.a, bazaar.a_id, old, reference="BFG7H2K1LM").status_code == 200
    bills = finance.get("/admin/bills").json()["bills"]
    assert [one["id"] for one in bills] == [old, new]
    first = bills[0]
    assert (first["shop_name"], first["claim"]["amount_santim"], first["claim"]["reference"]) == (
        "Alpha", FEE, "BFG7H2K1LM",
    )  # fmt: skip
    told = finance.get("/admin/bills", params={"status": "told"}).json()["bills"]
    assert [one["id"] for one in told] == [old]
    today = {one["key"]: one for one in finance.get("/admin/today").json()["waiting"]}
    assert (today["bill_claims"]["count"], today["bill_claims"]["path"]) == (1, "bills?status=told")
    db.rollback()
    # The morning message counts the same list.
    counted = waiting.what_waits(
        db, datetime.now(UTC), user_id=uuid.uuid4(), role=StaffRole.FINANCE.value
    )
    assert [(one.key, one.count) for one in counted if one.key == "bill_claims"] == [
        ("bill_claims", 1)
    ]
    support = staff_client(db, "0911000771", StaffRole.SUPPORT)
    assert "bill_claims" not in {
        one["key"] for one in support.get("/admin/today").json()["waiting"]
    }
    assert _answer(finance, old, "all").status_code == 200
    today = {one["key"] for one in finance.get("/admin/today").json()["waiting"]}
    assert "bill_claims" not in today


def test_a_payment_that_nobody_announced_is_written_down_as_before_and_never_twice(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    route = f"/admin/bills/{bill}/paid"
    part = {"method": "bank_transfer", "amount_santim": 20_000, "seen_santim": 0}
    assert finance.post(route, json=part).status_code == 200
    # The press that comes twice, and a page that is older than the payment.
    twice = finance.post(route, json=part)
    assert (twice.status_code, error_code(twice)) == (409, "bill_changed")
    assert (_of(db, bill).came_santim, _of(db, bill).status) == (20_000, "sent")
    # Without an amount: all that is left.
    rest = finance.post(route, json={"method": "telebirr", "reference": "TB-88231"})
    assert rest.json()["bill"]["status"] == "paid"
    assert [one["amount_santim"] for one in rest.json()["bill"]["payments"]] == [20_000, 35_500]
    assert error_code(finance.post(route, json={"method": "telebirr"})) == "bill_already_paid"
    # While the shop's own word waits, that is answered.
    other = _sent(finance, db, bazaar.a_id, NOVEMBER)
    assert _say(bazaar.a, bazaar.a_id, other).status_code == 200
    waits = finance.post(f"/admin/bills/{other}/paid", json={"method": "telebirr"})
    assert (waits.status_code, error_code(waits)) == (409, "bill_claim_waits")
    assert _receivable(db, bazaar.a_id) == -FEE


# -- 6: a part, too much, twice -------------------------------------------------------------------------


def test_a_part_counts_and_the_shop_has_three_days_for_the_rest(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    _age(db, bill, 22)
    assert _work(db) == 2
    assert _say(bazaar.a, bazaar.a_id, bill).status_code == 200
    before = datetime.now(UTC)
    assert error_code(_answer(finance, bill, "part")) == "bill_payment_amount"
    answered = _answer(finance, bill, "part", amount_santim=30_000)
    assert answered.status_code == 200, answered.text
    page = _shop_reads(bazaar, bill)
    assert (page["status"], page["came_santim"], page["left_santim"]) == ("sent", 30_000, 25_500)
    assert datetime.fromisoformat(page["due_at"]) >= before + payments.REST_WITHIN
    assert (_told(db, "bill.part"), _told(db, "bill.paid")) == (1, 0)
    assert _receivable(db, bazaar.a_id) == -30_000
    fees = bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["fees"]
    assert (fees["bills_to_pay"], fees["to_pay_santim"]) == (1, 25_500)
    # Three days in which it pauses nothing; then it does, and no second reminder comes.
    assert _work(db, before + payments.REST_WITHIN - timedelta(minutes=1)) == 0
    assert not _paused(db, bazaar.a_id)
    assert _work(db, datetime.now(UTC) + payments.REST_WITHIN + timedelta(minutes=1)) == 1
    assert _paused(db, bazaar.a_id)
    assert _told(db, "bill.overdue") == 1
    # The rest.
    assert _say(bazaar.a, bazaar.a_id, bill, 25_500, "BFG7H2K1LQ").status_code == 200
    assert _answer(finance, bill, "all").status_code == 200
    page = _shop_reads(bazaar, bill)
    assert (page["status"], page["left_santim"]) == ("paid", 0)
    assert [(one["kind"], one["amount_santim"]) for one in page["payments"]] == [
        ("paid", 30_000), ("paid", 25_500),
    ]  # fmt: skip
    assert _told(db, "bill.paid") == 1


def test_a_part_before_the_due_day_does_not_make_it_earlier(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    due = _of(db, bill).due_at
    assert _say(bazaar.a, bazaar.a_id, bill, 10_000).status_code == 200
    # All of what the shop said is there, and it is less than the bill.
    assert _answer(finance, bill, "all").status_code == 200
    row = _of(db, bill)
    assert (row.status, row.came_santim, row.pay_by) == ("sent", 10_000, due)
    assert due is not None
    assert _work(db, due + timedelta(minutes=1)) == 1  # its one reminder
    assert _told(db, "bill.overdue") == 1
    assert _work(db, due + timedelta(days=7, minutes=1)) == 1
    assert _paused(db, bazaar.a_id)


def test_what_is_too_much_comes_off_the_next_bill(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    first = _sent(finance, db, bazaar.a_id, OCTOBER)
    assert _say(bazaar.a, bazaar.a_id, first, FEE + 40_000).status_code == 200
    paid = _answer(finance, first, "all").json()["bill"]
    assert (paid["status"], paid["came_santim"], paid["over_waits_santim"]) == ("paid", FEE, 40_000)
    # The draft says what will come off it; once it is sent, it has.
    second = _draft(db, bazaar.a_id, NOVEMBER, 30_000)
    third = _draft(db, bazaar.a_id, DECEMBER, 50_000)
    assert finance.get(f"/admin/bills/{second}").json()["bill"]["comes_off_santim"] == 30_000
    covered = finance.post(f"/admin/bills/{second}/send").json()["bill"]
    assert (covered["status"], covered["left_santim"]) == ("paid", 0)
    assert (_told(db, "bill.covered"), _told(db, "bill.sent")) == (1, 1)
    asks = finance.post(f"/admin/bills/{third}/send").json()["bill"]
    assert (asks["status"], asks["came_santim"], asks["left_santim"]) == ("sent", 10_000, 40_000)
    # Both sides see it, on both bills.
    number = _of(db, first).number
    carried = _shop_reads(bazaar, third)["payments"]
    assert [(one["kind"], one["amount_santim"], one["from_number"]) for one in carried] == [
        ("carried", 10_000, number)
    ]
    page = _shop_reads(bazaar, first)
    assert [(one["amount_santim"], one["month"]) for one in page["went_on"]] == [
        (30_000, "2026-11-01"), (10_000, "2026-12-01"),
    ]  # fmt: skip
    assert page["over_waits_santim"] == 0
    # The database lets nobody take over more than there was, and only for another bill of the shop.
    payment, paid_for = db.execute(select(BillPayment.id, BillPayment.bill_id)).one()
    others, fourth = _draft(db, bazaar.b_id, NOVEMBER), _draft(db, bazaar.a_id, date(2027, 1, 1))
    for bill, why in (
        (fourth, "too much of the payment"),
        (str(paid_for), "another bill of the same shop"),
        (others, "another bill of the same shop"),
    ):
        db.add(BillCarried(payment_id=payment, bill_id=uuid.UUID(bill), amount_santim=1))
        with pytest.raises(DBAPIError, match=why):
            db.flush()
        db.rollback()


def test_a_bill_that_was_paid_twice(bazaar: Bazaar, db: Session, finance: ApiClient) -> None:
    first = _sent(finance, db, bazaar.a_id, OCTOBER)
    later = _sent(finance, db, bazaar.a_id, NOVEMBER, FEE)
    assert _say(bazaar.a, bazaar.a_id, first).status_code == 200
    assert _answer(finance, first, "all").status_code == 200
    # The shop says it itself, of a bill that is paid already; the later one, which it was sent,
    # is paid by it.
    _age(db, later, 22)
    assert _work(db) == 2
    assert _say(bazaar.a, bazaar.a_id, first, reference="BFG7H2K1LZ").status_code == 200
    assert _answer(finance, first, "all").status_code == 200
    assert (_of(db, later).status, _paused(db, bazaar.a_id)) == ("paid", False)
    # The one that opens the shop again says so in the same message (D-187).
    told = [_told(db, f"bill.{one}") for one in ("paid", "paid_open_again", "resumed")]
    assert told == [2, 1, 0]
    assert _receivable(db, bazaar.a_id) == -2 * FEE
    # Staff write a third one down: only with what they have seen.
    route = f"/admin/bills/{first}/paid"
    body: dict[str, Any] = {"method": "telebirr", "amount_santim": 700, "once_more": True}
    assert error_code(finance.post(route, json=body)) == "bill_changed"
    assert finance.post(route, json={**body, "seen_santim": 2 * FEE}).status_code == 200
    assert error_code(finance.post(route, json={**body, "seen_santim": 2 * FEE})) == "bill_changed"
    assert _shop_reads(bazaar, first)["over_waits_santim"] == 700


def test_what_a_closed_shop_paid_too_much_is_owed_to_its_owner(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="closed"))
    db.commit()
    assert _say(bazaar.a, bazaar.a_id, bill).status_code == 403  # its pages are gone
    body = {"paid_on": _today().isoformat(), "method": "telebirr", "amount_santim": 60_000,
            "reference": "BFG7H2K1LM", "stands": "0.0."}  # fmt: skip
    assert error_code(bazaar.b.post(f"/seller/owed/{bill}/claim", json=body)) == "bill_not_found"
    said = bazaar.a.post(f"/seller/owed/{bill}/claim", json=body)
    assert said.status_code == 200, said.text
    assert said.json()["bills"][0]["claim"]["amount_santim"] == 60_000
    # Its word opens no new shop; the money does.
    invite_seller(bazaar.staff, A_PHONE)
    again = application_body(tin="0099887766", trade_name="Second Try")
    assert error_code(bazaar.a.post("/seller/applications", json=again)) == "earlier_bill_unpaid"
    assert _answer(finance, bill, "all").status_code == 200
    db.rollback()
    assert billing.credit_of(db, uuid.UUID(bazaar.a_id), datetime.now(UTC)) == 4_500
    assert bazaar.a.post("/seller/applications", json=again).status_code == 201


# -- 7: news of it ------------------------------------------------------------------------------------


def test_what_is_no_longer_true_is_not_told(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    params = {"seller_id": bazaar.a_id, "bill_id": bill}

    def true() -> set[str]:
        db.rollback()
        kinds = ("sent", "covered", "overdue", "paused", "paid", "part", "nothing", "resumed")
        now = datetime.now(UTC)
        return {one for one in kinds if order_email.still_true(db, f"bill.{one}", params, now)}

    assert true() == {"sent", "part", "resumed"}
    _age(db, bill, 15)
    assert _work(db) == 1
    assert true() == {"sent", "overdue", "part", "resumed"}
    _say(bazaar.a, bazaar.a_id, bill)
    assert true() == {"sent", "part", "resumed"}  # it said that it paid: no reminder
    _answer(finance, bill, "nothing", words="Nothing came.")
    assert true() == {"sent", "overdue", "part", "nothing", "resumed"}
    # A part came by another way: it is due in three days, and "no money came" is not true any more.
    body = {"method": "telebirr", "amount_santim": 5_000, "seen_santim": 0}
    assert finance.post(f"/admin/bills/{bill}/paid", json=body).status_code == 200
    assert true() == {"sent", "part", "resumed"}
    _age(db, bill, 40)
    _work(db, datetime.now(UTC) + timedelta(days=4))
    assert "paused" in true()
    assert "resumed" not in true()
    _say(bazaar.a, bazaar.a_id, bill)
    _answer(finance, bill, "all")
    assert true() == {"paid", "covered", "resumed"}


# -- 8: the books say the same --------------------------------------------------------------------------


def _file(admin: ApiClient, kind: str) -> list[dict[str, str]]:
    today = _today().isoformat()
    made = admin.get(f"/admin/exports/{kind}", params={"first_day": today, "last_day": today})
    assert made.status_code == 200, made.text
    return list(csv.DictReader(io.StringIO(made.content.decode("utf-8-sig"))))


def test_the_files_the_ledger_and_the_bills_say_the_same_sums(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    first = _sent(finance, db, bazaar.a_id, OCTOBER)
    second = _sent(finance, db, bazaar.a_id, NOVEMBER, 90_000)
    _say(bazaar.a, bazaar.a_id, first, 100_000, "=HYPERLINK")
    assert _say(bazaar.a, bazaar.a_id, first, 100_000, "BFG7H2K1LM").status_code == 200
    _answer(finance, first, "all")
    finance.post(f"/admin/bills/{second}/paid", json={"method": "bank_transfer", "amount_santim": 5_000, "seen_santim": 44_500})  # fmt: skip
    admin = bazaar.staff
    rows = _file(admin, "bill-payments")
    numbers = [_of(db, first).number, _of(db, second).number]
    assert [
        (r["bill_number"], r["bill_month"], r["store"], r["reference"], r["amount_santim"],
         r["for_this_bill_etb"], r["too_much_etb"])
        for r in rows
    ] == [
        (numbers[0], "2026-10", "alpha", "BFG7H2K1LM", "100000", "555.00", "445.00"),
        (numbers[1], "2026-11", "alpha", "", "5000", "50.00", "0.00"),
    ]  # fmt: skip
    ledger = [r for r in _file(admin, "ledger") if r["kind"] == "bill_payment"]
    assert sorted(r["amount_santim"] for r in ledger if r["direction"] == "debit") == ["100000", "5000"]  # fmt: skip
    assert all(any(number in r["description"] for number in numbers) for r in ledger)
    assert _of(db, second).came_santim == 44_500 + 5_000
    (balance,) = _file(admin, "seller-balances")
    assert int(balance["balance_at_end_santim"]) == -105_000
    # The daily look over the books finds nothing, and finds it when they differ.
    now = datetime.now(UTC)
    db.rollback()
    assert not [one for one in checks.fees_and_ledger(db, now) if "bill" in one.summary]
    # An answer that says "it is here" without any money written down.
    third = _sent(finance, db, bazaar.b_id, OCTOBER)
    assert _say(bazaar.b, bazaar.b_id, third).status_code == 200
    db.rollback()
    db.execute(
        update(BillClaim).where(BillClaim.bill_id == uuid.UUID(third)).values(
            answer="all", answered_at=now,
            answered_by_user_id=select(BillClaim.said_by_user_id).where(
                BillClaim.bill_id == uuid.UUID(third)).scalar_subquery(),
        )
    )  # fmt: skip
    assert any("answer(s)" in one.summary for one in checks.fees_and_ledger(db, now))
    db.rollback()
    db.execute(
        update(SellerBill).where(SellerBill.id == uuid.UUID(second)).values(came_santim=49_501)
    )
    assert any("bill" in one.summary for one in checks.fees_and_ledger(db, now))
    db.rollback()


# -- what the review of D-175 found ---------------------------------------------------------------------


def test_a_page_that_is_older_than_the_answer_says_nothing_more(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    # Opened by two of the shop at the same moment: the second one reads what the first has said.
    assert _say(bazaar.a, bazaar.a_id, bill, 20_000, "BFG7H2K1LM").status_code == 200
    second = _say(bazaar.a, bazaar.a_id, bill, 20_000, "BFG7H2K1LN", stands="0.0.")
    assert (second.status_code, error_code(second)) == (409, "bill_said_changed")
    old = _shop_reads(bazaar, bill)["stands"]
    assert _say(bazaar.a, bazaar.a_id, bill, 21_000, "BFG7H2K1LM").status_code == 200
    # A correction of what somebody else has corrected already.
    stale = _say(bazaar.a, bazaar.a_id, bill, 22_000, "BFG7H2K1LM", stands=old)
    assert error_code(stale) == "bill_said_changed"
    # Counted in the meantime: the same money is not said, and looked for, once more.
    assert _answer(finance, bill, "all").status_code == 200
    late = _say(bazaar.a, bazaar.a_id, bill, 21_000, "BFG7H2K1LM", stands="0.0.")
    assert error_code(late) == "bill_said_changed"
    assert (_of(db, bill).came_santim, _shop_reads(bazaar, bill)["claim"]) == (21_000, None)
    missing = bazaar.a.post(
        f"/seller/{bazaar.a_id}/bills/{bill}/claim",
        json={"paid_on": _today().isoformat(), "method": "telebirr", "amount_santim": 5,
              "reference": "BFG7H2K1LM"},
    )  # fmt: skip
    assert error_code(missing) == "validation_failed"
    # And from a page of now it is; one of before the answer "nothing" does not say it again.
    old = _shop_reads(bazaar, bill)["stands"]
    assert _say(bazaar.a, bazaar.a_id, bill, 34_500, "BFG7H2K1LQ").status_code == 200
    assert _answer(finance, bill, "nothing", words="Nothing came.").status_code == 200
    late = _say(bazaar.a, bazaar.a_id, bill, 34_500, "BFG7H2K1LQ", stands=old)
    assert error_code(late) == "bill_said_changed"


def test_money_that_came_from_another_bill_is_not_said_again_from_an_old_page(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    """One transfer for two bills, said of the first: it pays the second, whose page was open."""
    first, second = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.a_id, NOVEMBER)
    assert _say(bazaar.a, bazaar.a_id, second).status_code == 200
    assert _answer(finance, second, "nothing", words="Nothing came.").status_code == 200
    params = {"seller_id": bazaar.a_id, "bill_id": second}
    db.rollback()
    assert order_email.still_true(db, "bill.nothing", params, datetime.now(UTC))
    old = _shop_reads(bazaar, second)["stands"]
    assert _say(bazaar.a, bazaar.a_id, first, 2 * FEE, "BFG7H2K1LQ").status_code == 200
    assert _answer(finance, first, "all").status_code == 200
    assert _of(db, second).status == "paid"
    assert not order_email.still_true(db, "bill.nothing", params, datetime.now(UTC))
    late = _say(bazaar.a, bazaar.a_id, second, FEE, "BFG7H2K1LQ", stands=old)
    assert (late.status_code, error_code(late)) == (409, "bill_said_changed")
    route = f"/admin/bills/{second}/paid"
    body = {"method": "telebirr", "amount_santim": FEE, "once_more": True, "seen_santim": 0}
    assert error_code(finance.post(route, json=body)) == "bill_changed"
    assert _receivable(db, bazaar.a_id) == -2 * FEE


def test_staff_see_a_reference_that_is_counted_already_and_the_shop_does_not(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    first, second = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.b_id)
    assert _say(bazaar.a, bazaar.a_id, first, reference="BFG7H2K1LM").status_code == 200
    page = finance.get(f"/admin/bills/{first}").json()["bill"]
    assert page["reference_counted"] == []
    assert _answer(finance, first, "all").status_code == 200
    # Another shop says the same reference.
    said = _say(bazaar.b, bazaar.b_id, second, reference="bfg7 h2k1lm")
    assert (said.status_code, said.json()["bill"]["reference_counted"]) == (200, [])
    (counted,) = finance.get(f"/admin/bills/{second}").json()["bill"]["reference_counted"]
    assert (counted["number"], counted["shop_name"], counted["amount_santim"]) == (
        _of(db, first).number, "Alpha", FEE,
    )  # fmt: skip
    assert _answer(finance, second, "nothing", words="It is another shop's.").status_code == 200
    # And by hand it is not written down a second time.
    body = {"method": "telebirr", "reference": "BFG7 H2K1 LM"}
    refused = finance.post(f"/admin/bills/{second}/paid", json=body)
    assert (refused.status_code, error_code(refused)) == (409, "bill_reference_counted")
    # Unless staff have looked: one transfer for two shops, or its rest.
    looked = {**body, "same_reference": True}
    assert finance.post(f"/admin/bills/{second}/paid", json=looked).status_code == 200


def test_what_is_too_much_counts_as_a_part_of_another_bill(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    """The oldest of the bills first; and the one that it reaches only in part has its three days,
    its shop sells again, and is told."""
    second = _sent(finance, db, bazaar.a_id, NOVEMBER)
    third = _sent(finance, db, bazaar.a_id, DECEMBER)
    first = _sent(finance, db, bazaar.a_id, OCTOBER)
    for bill in (second, third):
        _age(db, bill, 22)
    assert _work(db) == 4
    assert _paused(db, bazaar.a_id)
    before = datetime.now(UTC)
    assert _say(bazaar.a, bazaar.a_id, first, 2 * FEE + 10_000).status_code == 200
    assert _answer(finance, first, "all").status_code == 200
    assert [_of(db, one).status for one in (first, second, third)] == ["paid", "paid", "sent"]
    row = _of(db, third)
    assert (row.came_santim, row.paused_at) == (10_000, None)
    assert row.rest_due_at is not None
    assert row.rest_due_at >= before + payments.REST_WITHIN
    # One of the two that are paid says that the shop sells again (D-187).
    told = [_told(db, f"bill.{one}") for one in ("paid", "paid_open_again", "part", "resumed")]
    assert (_paused(db, bazaar.a_id), told) == (False, [1, 1, 1, 0])
    assert _work(db, before + payments.REST_WITHIN - timedelta(minutes=1)) == 0
    assert _work(db, datetime.now(UTC) + payments.REST_WITHIN + timedelta(minutes=1)) == 1
    assert _paused(db, bazaar.a_id)


def test_an_answer_that_says_it_is_due_takes_the_place_of_the_reminder(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    """One that came before any reminder, on a bill past its day: the shop hears each step once, no
    page says that a reminder was sent, and the pause comes all the same."""
    for bill, shop, shop_id, found, more in (
        (_sent(finance, db, bazaar.a_id), bazaar.a, bazaar.a_id, "nothing", {"words": "Nothing."}),
        (_sent(finance, db, bazaar.b_id), bazaar.b, bazaar.b_id, "part", {"amount_santim": 5}),
    ):
        assert _say(shop, shop_id, bill).status_code == 200
        _age(db, bill, 30)
        assert _answer(finance, bill, found, **more).status_code == 200
        row = _of(db, bill)
        assert (row.reminded_at, row.told_at is None) == (None, False)
    soon = datetime.now(UTC)
    assert _work(db, soon) == 0
    assert _work(db, soon + payments.AFTER_NOTHING + timedelta(minutes=1)) == 1
    assert (_paused(db, bazaar.a_id), _paused(db, bazaar.b_id)) == (True, False)
    assert _work(db, soon + payments.REST_WITHIN + timedelta(minutes=1)) == 1
    assert (_paused(db, bazaar.b_id), _told(db, "bill.overdue")) == (True, 0)


def test_the_day_to_pay_is_of_a_bill_that_nobody_looks_at(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    old, new = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.a_id, NOVEMBER)
    _age(db, old, 20)
    days = {bill: _of(db, bill).due_at for bill in (old, new)}

    def due() -> datetime:
        fees = bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["fees"]
        return datetime.fromisoformat(fees["due_at"])

    assert due() == days[old]
    assert _say(bazaar.a, bazaar.a_id, old).status_code == 200
    assert due() == days[new]
    assert _say(bazaar.a, bazaar.a_id, new, reference="BFG7H2K1LN").status_code == 200
    assert due() == days[old]


def test_the_database_takes_a_payment_only_for_what_it_was_said_of(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill, other = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.a_id, NOVEMBER)
    assert _say(bazaar.a, bazaar.a_id, bill, 10_000).status_code == 200
    assert _answer(finance, bill, "all").status_code == 200
    db.rollback()
    with pytest.raises(DBAPIError, match="never becomes less"):
        db.execute(update(SellerBill).where(SellerBill.id == uuid.UUID(bill)).values(came_santim=9))
    db.rollback()
    assert _say(bazaar.a, bazaar.a_id, other).status_code == 200
    db.rollback()
    claim = db.scalar(select(BillClaim).where(BillClaim.bill_id == uuid.UUID(other)))
    assert claim is not None
    paid = db.scalars(select(BillPayment)).one()
    row = {"bill_id": bill, "claim": claim.id, "user": claim.said_by_user_id,
           "posted": paid.ledger_transaction_id}  # fmt: skip
    with pytest.raises(DBAPIError, match="said this payment of another bill"):
        db.execute(
            text("insert into seller_bill_payments (id, bill_id, claim_id, method, amount_santim, "
                 "for_bill_santim, recorded_by_user_id, ledger_transaction_id) values "
                 "(gen_random_uuid(), :bill_id, :claim, 'telebirr', 5, 5, :user, :posted)"),
            row,
        )  # fmt: skip
    db.rollback()
    # Two words of one bill never wait at the same time.
    with pytest.raises(DBAPIError, match="uq_seller_bill_claims_one_waits"):
        db.execute(
            text("insert into seller_bill_claims (id, bill_id, said_by_user_id, paid_on, method, "
                 "amount_santim, reference) select gen_random_uuid(), bill_id, said_by_user_id, "
                 "paid_on, method, 7, reference from seller_bill_claims where id = :claim"),
            {"claim": row["claim"]},
        )  # fmt: skip
    db.rollback()


def test_small_rules_of_paying_a_bill(bazaar: Bazaar, db: Session, finance: ApiClient) -> None:
    first, second = _sent(finance, db, bazaar.a_id), _sent(finance, db, bazaar.b_id)
    # Whoever has waited longest is first, whatever the month.
    assert _say(bazaar.b, bazaar.b_id, second).status_code == 200
    assert _say(bazaar.a, bazaar.a_id, first, reference="BFG7H2K1LN").status_code == 200
    assert [one["id"] for one in finance.get("/admin/bills").json()["bills"]] == [second, first]
    # A part that is all that was said is "all of it".
    assert _answer(finance, first, "part", amount_santim=FEE).status_code == 200
    page = _shop_reads(bazaar, first)
    assert (page["status"], page["claims"][-1]["answer"]) == ("paid", "all")
    # Written down: not of a day to come; and an amount only with what the page has shown.
    third = _sent(finance, db, bazaar.a_id, NOVEMBER)
    body = {"method": "telebirr", "amount_santim": 5_000, "seen_santim": 0}
    tomorrow = (_today() + timedelta(days=1)).isoformat()
    route = f"/admin/bills/{third}/paid"
    assert error_code(finance.post(route, json={**body, "paid_on": tomorrow})) == "bill_payment_day"
    assert error_code(finance.post(route, json={**body, "seen_santim": None})) == "bill_changed"
    # What is owed is what is left.
    assert finance.post(route, json=body).status_code == 200
    (owed,) = bazaar.a.get("/seller/owed").json()["bills"]
    assert (owed["id"], owed["left_santim"]) == (third, FEE - 5_000)
    # A member of staff in a staff session says nothing for a shop.
    claim = {"paid_on": _today().isoformat(), "method": "telebirr", "amount_santim": FEE,
             "reference": "BFG7H2K1LP", "stands": "5000.0."}  # fmt: skip
    refused = finance.post(f"/seller/owed/{third}/claim", json=claim)
    assert (refused.status_code, error_code(refused)) == (403, "seller_session_required")
    # One that what was paid before covers goes out also while nobody knows where to pay.
    assert _say(bazaar.a, bazaar.a_id, third, 100_000, "BFG7H2K1LQ").status_code == 200
    assert _answer(finance, third, "all").status_code == 200
    covered = _draft(db, bazaar.a_id, DECEMBER, 40_000)
    settings_store.set_setting(db, "billing.markx_payment_details", "")
    db.commit()
    assert finance.post(f"/admin/bills/{covered}/send").json()["bill"]["status"] == "paid"


@pytest.mark.parametrize("kind", ["sent", "covered", "overdue", "paused", "paid", "part", "nothing"])  # fmt: skip
def test_the_news_of_a_bill_leads_to_it_with_one_press(kind: str) -> None:
    shop, bill = str(uuid.uuid4()), str(uuid.uuid4())
    for language, words in (("en", "Open the bill"), ("am", "የሂሳብ መጠየቂያውን ክፈት")):
        made = keyboards.for_notification(
            f"bill.{kind}", {"seller_id": shop, "bill_id": bill}, language
        )
        assert made is not None
        ((button,),) = made["inline_keyboard"]
        assert button["text"] == words
        assert str(button).count(f"/{language}/seller/{shop}/bills/{bill}") == 1
