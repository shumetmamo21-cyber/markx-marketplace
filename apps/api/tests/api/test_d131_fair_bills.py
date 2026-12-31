"""Fair bills (the founder's request of 23 December 2026, part 2; D-131):

* staff decide nothing about a bill or a fee of a shop they belong to;
* whoever still owes MarkX a bill of an earlier shop pays it before they open
  another, and the page says how;
* the founding shops' free months are given once, to a person and to a TIN;
* staff see what went before an application; the applicant hears nothing of
  a shop that was not theirs.

Every test here fails on the code before D-131.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole, User
from markx.audit.models import AuditLog
from markx.billing import service as billing
from markx.billing.models import SellerBill
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.payments.models import CommissionRule, FeeCharge
from markx.sellers.models import Seller, SellerMember
from tests.api.test_d116_fees_and_bills import (
    A128,
    _after_this_month,
    _bill,
    _complete,
    _migration,
    _order,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    application_body,
    invite_seller,
    join_team,
    make_seller,
    staff_client,
    start_application,
    submit_application,
)
from tests.money import say_where_shops_pay

OWNER = "0911000001"
TIN = "0012345678"


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def rule(db: Session, bazaar: Bazaar) -> None:
    """The founder's 3%, added exactly as the migration adds it (D-116)."""
    assert _migration().add_founders_rule(db.connection()) is True
    say_where_shops_pay(db)


def _sent_bill(
    db: Session,
    seller_id: str,
    month: date = date(2026, 10, 1),
    total: int = 55_500,
    *,
    draft: bool = False,
) -> uuid.UUID:
    """A bill the shop was sent and has not paid (or, `draft`, not sent yet)."""
    now = datetime.now(UTC)
    bill = SellerBill(
        seller_id=uuid.UUID(seller_id), month=month, status="draft" if draft else "sent", sales_santim=total * 30,
        fees_santim=total, reversals_santim=0, credit_santim=0, total_santim=total, sent_at=None if draft else now,
        due_at=None if draft else now + timedelta(days=7),
    )  # fmt: skip
    db.add(bill)
    db.commit()
    return bill.id


def _apply(client: ApiClient, tin: str = "0099887766", name: str = "Second Try") -> Any:
    return client.post("/seller/applications", json=application_body(tin=tin, trade_name=name))


def _refusals(db: Session) -> list[tuple[str, str]]:
    db.rollback()
    return [
        (str((e.after or {})["attempted"]), str((e.after or {})["reason"]))
        for e in db.scalars(
            select(AuditLog)
            .where(AuditLog.action == "staff.conflict_refused")
            .order_by(AuditLog.occurred_at, AuditLog.id)
        )
    ]


# == 1. nobody decides the bill of their own shop ===================================================


@pytest.mark.usefixtures("rule")
def test_staff_decide_no_bill_and_no_fee_of_their_own_shop(bazaar: Bazaar, db: Session) -> None:
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    _, after = _after_this_month()
    assert billing.prepare_monthly_bills(db, after) == 1
    db.commit()
    bill = _bill(db, bazaar.a_id)
    # A member of staff who is a manager of Alpha as well.
    person = ApiClient()
    person.sign_in("0911000077")
    join_team(bazaar.a, bazaar.a_id, person)
    insider = staff_client(db, "0911000077", StaffRole.SUPER_ADMIN)
    tries = [
        (f"/admin/bills/{bill.id}/send", {}),
        (f"/admin/seller-orders/{part}/fee-reversal", {"reason": "refunded", "note": "Given back"}),
    ]
    for path, body in tries:
        refused = insider.post(path, json=body)
        assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest"), path
    assert _bill(db, bazaar.a_id).status == "draft"
    assert bazaar.staff.post(f"/admin/bills/{bill.id}/send").status_code == 200
    refused = insider.post(f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"})
    assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest")
    assert _bill(db, bazaar.a_id).status == "sent"
    charge = db.scalars(select(FeeCharge)).one()
    assert charge.reversed_at is None
    assert _refusals(db) == [
        ("bill.send", "own_store"),
        ("fee.reverse", "own_store"),
        ("bill.mark_paid", "own_store"),
    ]
    # They still read it, and somebody else decides.
    assert insider.get(f"/admin/bills/{bill.id}").status_code == 200
    paid = bazaar.staff.post(f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"})
    assert paid.status_code == 200, paid.text


@pytest.mark.usefixtures("rule")
def test_staff_take_back_no_fee_on_their_own_order(bazaar: Bazaar, db: Session) -> None:
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    phone = buyer.get("/me").json()["phone"].replace("+251", "0")
    insider = staff_client(db, phone, StaffRole.SUPER_ADMIN)
    body = {"reason": "returned", "note": "Brought back"}
    refused = insider.post(f"/admin/seller-orders/{part}/fee-reversal", json=body)
    assert (refused.status_code, error_code(refused)) == (403, "conflict_own_order")
    assert bazaar.staff.post(
        f"/admin/seller-orders/{part}/fee-reversal", json=body
    ).status_code == 200  # fmt: skip


# == 2. an unpaid bill of an earlier shop comes first ================================================


@pytest.mark.founders_open_applications
def test_whoever_owes_a_bill_opens_no_new_shop_until_it_is_paid(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    owner, seller_id = make_seller(staff, OWNER)
    settings_store.set_setting(
        db, "billing.markx_payment_details", f"telebirr 0911 000 000, {BRAND}"
    )
    db.commit()
    assert owner.post(f"/seller/{seller_id}/close").status_code == 200
    bill_id = _sent_bill(db, seller_id)
    # The page says so, and how to pay.
    eligibility = owner.get("/seller/eligibility").json()
    assert (eligibility["may_apply"], eligibility["owes"]) == (False, True)
    owed = owner.get("/seller/owed").json()
    assert [(b["id"], b["total_santim"], b["month"]) for b in owed["bills"]] == [
        (str(bill_id), 55_500, "2026-10-01")
    ]
    assert owed["payment_details"] == f"telebirr 0911 000 000, {BRAND}"
    refused = _apply(owner)
    assert (refused.status_code, error_code(refused)) == (409, "earlier_bill_unpaid")
    # Paid: they may apply at once.
    paid = staff.post(f"/admin/bills/{bill_id}/paid", json={"method": "bank_transfer"})
    assert paid.status_code == 200, paid.text
    assert owner.get("/seller/eligibility").json()["may_apply"] is True
    assert owner.get("/seller/owed").json()["bills"] == []
    assert _apply(owner).status_code == 201


@pytest.mark.founders_open_applications
def test_a_bill_that_comes_while_the_application_is_written_is_paid_first(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    _, seller_id = make_seller(staff, OWNER)
    second, draft_id = start_application(staff, OWNER, tin="0099887766", trade_name="Second")
    bill_id = _sent_bill(db, seller_id)
    with pytest.raises(AssertionError, match="earlier_bill_unpaid"):
        submit_application(second, draft_id)
    assert (
        staff.post(f"/admin/bills/{bill_id}/paid", json={"method": "telebirr"}).status_code == 200
    )
    assert second.post(f"/seller/{draft_id}/submit").status_code == 200


@pytest.mark.founders_open_applications
@pytest.mark.parametrize("what", ["a draft", "nothing to pay", "paid", "somebody else's"])
def test_only_a_bill_that_was_sent_and_is_not_paid_stands_in_the_way(
    db: Session, what: str
) -> None:
    staff = staff_client(db, "0911000200")
    owner, seller_id = make_seller(staff, OWNER)
    if what == "somebody else's":
        _, other = make_seller(staff, "0911000002", tin="0011111111")
        _sent_bill(db, other)
        # A manager of a shop that owes: it is not their shop.
        join_team(_signed_in("0911000002"), other, owner)
    else:
        total = 0 if what == "nothing to pay" else 100
        bill_id = _sent_bill(db, seller_id, total=total, draft=what == "a draft")
        if what == "paid":
            staff.post(f"/admin/bills/{bill_id}/paid", json={"method": "telebirr"})
    assert owner.get("/seller/eligibility").json()["owes"] is False
    assert _apply(owner).status_code == 201


def _signed_in(phone: str) -> ApiClient:
    client = ApiClient()
    client.sign_in(phone)
    return client


def test_signing_in_is_needed_to_read_what_one_owes() -> None:
    assert ApiClient().get("/seller/owed").status_code == 401


# == 3. the free months are given once ================================================================


def _free(db: Session, seller_id: str) -> bool:
    db.rollback()
    return (
        db.scalar(
            select(func.count())
            .select_from(CommissionRule)
            .where(
                CommissionRule.scope == "founding",
                CommissionRule.seller_id == uuid.UUID(seller_id),
            )
        )
        == 1
    )


@pytest.mark.founders_free_months
def test_a_person_gets_the_free_months_once(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    owner, first = make_seller(staff, OWNER)
    assert _free(db, first)
    assert owner.post(f"/seller/{first}/close").status_code == 200
    _, second = make_seller(staff, OWNER, tin="0099887766", trade_name="Second")
    assert not _free(db, second)
    seller = db.get(Seller, uuid.UUID(second))
    assert seller is not None
    assert seller.is_founding is False
    # Somebody else, with a TIN of their own, gets them.
    _, other = make_seller(staff, "0911000002", tin="0011111111", trade_name="Other")
    assert _free(db, other)


@pytest.mark.founders_free_months
def test_a_tin_gets_the_free_months_once_whoever_applies(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    owner, first = make_seller(staff, OWNER, tin=TIN)
    assert owner.post(f"/seller/{first}/close").status_code == 200
    other, second = make_seller(staff, "0911000002", tin=TIN, trade_name="Second")
    assert not _free(db, second)
    # The new owner is told nothing about the earlier shop.
    seen = other.get(f"/seller/{second}").text + other.get("/me").text
    seen += other.get("/seller/owed").text + other.get("/me/notifications").text
    db.rollback()
    earlier = db.get(Seller, uuid.UUID(first))
    assert earlier is not None
    assert earlier.trade_name not in seen
    assert first not in seen


@pytest.mark.founders_free_months
def test_an_application_that_was_refused_does_not_use_them_up(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    client, first = start_application(staff, OWNER, tin=TIN)
    submit_application(client, first)
    assert (
        staff.post(f"/admin/sellers/{first}/reject", json={"reason": "Unreadable"}).status_code
        == 200
    )
    _, second = make_seller(staff, OWNER, tin=TIN)
    assert _free(db, second)


# == 4. what staff see of an application ==============================================================


@pytest.mark.founders_free_months
def test_staff_see_the_earlier_shops_of_the_person_and_of_the_tin(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    owner, mine = make_seller(staff, OWNER, tin="0011111111", trade_name="Mine Before")
    assert owner.post(f"/seller/{mine}/close").status_code == 200
    stranger, theirs = make_seller(staff, "0911000002", tin=TIN, trade_name="Theirs Before")
    assert stranger.post(f"/seller/{theirs}/close").status_code == 200
    refused, third = start_application(staff, OWNER, tin="0022222222", trade_name="Refused")
    submit_application(refused, third)
    staff.post(f"/admin/sellers/{third}/reject", json={"reason": "Unreadable licence"})
    make_seller(staff, "0911000003", tin="0033333333", trade_name="Unrelated")
    applicant, new = start_application(staff, OWNER, tin=TIN, trade_name="Now")
    submit_application(applicant, new)
    _sent_bill(db, theirs, total=12_300)
    seen = staff.get(f"/admin/sellers/{new}")
    assert seen.status_code == 200, seen.text
    shops = {shop["trade_name"]: shop for shop in seen.json()["earlier_shops"]}
    assert set(shops) == {"Mine Before", "Theirs Before", "Refused"}
    assert [
        (shops[name]["same_person"], shops[name]["same_tin"], shops[name]["had_free_months"])
        for name in ("Mine Before", "Theirs Before", "Refused")
    ] == [(True, False, True), (False, True, True), (True, False, False)]
    assert shops["Mine Before"]["status"] == "closed"
    assert shops["Mine Before"]["ended_at"] is not None
    assert shops["Refused"]["review_state"] == "rejected"
    assert shops["Refused"]["reason"] == "Unreadable licence"
    assert [b["total_santim"] for b in shops["Theirs Before"]["bills"]] == [12_300]
    # The applicant hears nothing of the other shop, nor that the TIN was used.
    told = applicant.get(f"/seller/{new}").text + applicant.get("/seller/eligibility").text
    told += applicant.get("/seller/owed").text + applicant.get(f"/seller/{new}/legal").text
    for secret in ("Theirs Before", theirs, "12300", "earlier"):
        assert secret not in told


@pytest.mark.founders_open_applications
def test_an_application_never_sent_stays_its_writers_own(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    client = _signed_in(OWNER)
    draft = _apply(client, name="Never Sent").json()["id"]
    assert client.post(f"/seller/{draft}/close").status_code == 200
    _, seller_id = make_seller(staff, OWNER)
    assert staff.get(f"/admin/sellers/{seller_id}").json()["earlier_shops"] == []


@pytest.mark.usefixtures("rule")
def test_staff_see_fees_that_are_on_no_bill_yet(bazaar: Bazaar, db: Session) -> None:
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    owner_id = db.scalar(
        select(SellerMember.user_id).where(SellerMember.seller_id == uuid.UUID(bazaar.a_id))
    )
    phone = db.scalar(select(User.phone).where(User.id == owner_id))
    assert phone is not None
    applicant, new = start_application(
        bazaar.staff, phone.replace("+251", "0"), tin="0077777777", trade_name="Another"
    )
    submit_application(applicant, new)
    [earlier] = bazaar.staff.get(f"/admin/sellers/{new}").json()["earlier_shops"]
    assert (earlier["seller_id"], earlier["not_billed_santim"]) == (bazaar.a_id, A128 * 3 // 100)
    # Once a bill is being prepared it stands there, not as unbilled.
    _, after = _after_this_month()
    billing.prepare_monthly_bills(db, after)
    db.commit()
    [earlier] = bazaar.staff.get(f"/admin/sellers/{new}").json()["earlier_shops"]
    assert earlier["not_billed_santim"] == 0
    assert [(b["status"], b["total_santim"]) for b in earlier["bills"]] == [
        ("draft", A128 * 3 // 100)
    ]


# == 5. a shop may still close; its bills stay ========================================================


@pytest.mark.usefixtures("rule")
def test_a_closed_shop_is_still_billed_and_staff_and_its_owner_see_it(
    bazaar: Bazaar,
    db: Session,
) -> None:
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/close").status_code == 200
    _, after = _after_this_month()
    assert billing.prepare_monthly_bills(db, after) == 1
    db.commit()
    bill = _bill(db, bazaar.a_id)
    assert bazaar.a.get("/seller/owed").json()["bills"] == []  # not sent yet
    assert [b["id"] for b in bazaar.staff.get("/admin/bills").json()["bills"]] == [str(bill.id)]
    assert bazaar.staff.post(f"/admin/bills/{bill.id}/send").status_code == 200
    assert [b["id"] for b in bazaar.a.get("/seller/owed").json()["bills"]] == [str(bill.id)]
    assert bazaar.a.get("/me/notifications").json()[0]["template"] == "bill.sent"
    assert bazaar.staff.post(
        f"/admin/bills/{bill.id}/paid", json={"method": "telebirr"}
    ).status_code == 200  # fmt: skip
    assert bazaar.a.get("/seller/owed").json()["bills"] == []


def test_an_invited_person_who_owes_is_told_so_and_not_that_they_lack_an_invitation(
    db: Session,
) -> None:
    staff = staff_client(db, "0911000200")
    owner, seller_id = make_seller(staff, OWNER)
    invite_seller(staff, OWNER)
    _sent_bill(db, seller_id)
    answer = owner.get("/seller/eligibility").json()
    assert (answer["invited"], answer["may_apply"], answer["owes"]) == (True, False, True)
    assert error_code(_apply(owner)) == "earlier_bill_unpaid"


# == what the independent review asked for ============================================================


@pytest.mark.founders_open_applications
@pytest.mark.usefixtures("rule")
def test_a_fee_taken_back_is_set_against_the_bill_of_a_closed_shop(
    bazaar: Bazaar, db: Session
) -> None:
    """A closed shop gets no later bill the credit could come off, so its owner
    must not be told to pay what MarkX owes them."""
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/close").status_code == 200
    _, after = _after_this_month()
    billing.prepare_monthly_bills(db, after)
    db.commit()
    bill = _bill(db, bazaar.a_id)
    assert bazaar.staff.post(f"/admin/bills/{bill.id}/send").status_code == 200
    fee = A128 * 3 // 100
    owed = bazaar.a.get("/seller/owed").json()
    assert ([b["total_santim"] for b in owed["bills"]], owed["credit_santim"]) == ([fee], 0)
    taken = bazaar.staff.post(
        f"/admin/seller-orders/{part}/fee-reversal",
        json={"reason": "refunded", "note": "Refunded by the shop"},
    )
    assert taken.status_code == 200, taken.text
    # MarkX owes as much as the bill: nothing is to pay, and staff see both.
    assert bazaar.a.get("/seller/owed").json()["bills"] == []
    assert bazaar.a.get("/seller/eligibility").json()["may_apply"] is True
    # A larger bill of another month is not covered: it is paid in full, once,
    # and what MarkX owes is told beside it, never taken off twice.
    second = _sent_bill(db, bazaar.a_id, date(2026, 9, 1), total=2 * fee)
    owed = bazaar.a.get("/seller/owed").json()
    assert [b["id"] for b in owed["bills"]] == [str(second)]
    assert owed["credit_santim"] == 0  # it covers the other one
    assert bazaar.a.get("/seller/eligibility").json()["owes"] is True
    third = _sent_bill(db, bazaar.a_id, date(2026, 8, 1), total=fee)
    # Two bills as large as the credit: it covers the older, and only that.
    assert [b["id"] for b in bazaar.a.get("/seller/owed").json()["bills"]] == [
        str(second), str(bill.id),
    ]  # fmt: skip
    for paid in (second, third):
        assert bazaar.staff.post(
            f"/admin/bills/{paid}/paid", json={"method": "telebirr"}
        ).status_code == 200  # fmt: skip
    assert bazaar.a.get("/seller/owed").json()["bills"] == []
    started = _apply(bazaar.a)
    assert started.status_code == 201, started.text
    submit_application(bazaar.a, started.json()["id"])
    seen = bazaar.staff.get(f"/admin/sellers/{started.json()['id']}").json()["earlier_shops"]
    assert [(s["credit_santim"], s["not_billed_santim"], len(s["bills"])) for s in seen] == [
        (fee, 0, 1)
    ]
    # The next month's job writes the credit down as a bill below nothing: the
    # same balance, and never shown to staff as something the shop has to pay.
    billing.prepare_monthly_bills(db, after + timedelta(days=32))
    db.commit()
    assert bazaar.a.get("/seller/eligibility").json()["owes"] is False
    [seen] = bazaar.staff.get(f"/admin/sellers/{started.json()['id']}").json()["earlier_shops"]
    assert (seen["credit_santim"], [b["total_santim"] for b in seen["bills"]]) == (fee, [fee])


@pytest.mark.founders_free_months
def test_working_in_a_founding_shop_takes_nobodys_own_free_months(db: Session) -> None:
    """Only shops a person opened count, and only the person who opens the new
    one, not the members of its team."""
    staff = staff_client(db, "0911000200")
    owner, founding = make_seller(staff, OWNER, tin="0011111111", trade_name="Founding")
    manager = ApiClient()
    manager.sign_in("0911000003")
    join_team(owner, founding, manager)
    _, own = make_seller(staff, "0911000003", tin="0022222222", trade_name="The Managers Own")
    assert _free(db, own)
    seen = staff.get(f"/admin/sellers/{own}").json()["earlier_shops"]
    assert seen == []  # the shop they only work in is not theirs


@pytest.mark.founders_open_applications
def test_staff_read_when_and_why_an_application_was_refused_and_no_paid_bill(db: Session) -> None:
    staff = staff_client(db, "0911000200")
    client, first = start_application(staff, OWNER, tin=TIN)
    submit_application(client, first)
    refused = staff.post(f"/admin/sellers/{first}/reject", json={"reason": "Unreadable"})
    assert refused.status_code == 200
    bill = _sent_bill(db, first)
    assert staff.post(f"/admin/bills/{bill}/paid", json={"method": "telebirr"}).status_code == 200
    _sent_bill(db, first, date(2026, 11, 1), total=0)
    again = _apply(client, tin=TIN)
    assert again.status_code == 201, again.text
    submit_application(client, again.json()["id"])
    [seen] = staff.get(f"/admin/sellers/{again.json()['id']}").json()["earlier_shops"]
    assert (seen["reason"], seen["bills"], seen["credit_santim"]) == ("Unreadable", [], 0)
    ended = datetime.fromisoformat(seen["ended_at"])
    assert datetime.now(UTC) - ended < timedelta(minutes=5)


@pytest.mark.usefixtures("rule")
def test_a_credit_smaller_than_the_bill_is_told_beside_it(bazaar: Bazaar, db: Session) -> None:
    buyer, order, part = _order(bazaar, {bazaar.a128["id"]: 1})
    _complete(bazaar, buyer, order, part)
    fee = A128 * 3 // 100
    taken = bazaar.staff.post(
        f"/admin/seller-orders/{part}/fee-reversal",
        json={"reason": "refunded", "note": "Refunded by the shop"},
    )
    assert taken.status_code == 200, taken.text
    # The sale and its fee taken back are on no bill yet: together nothing.
    bill = _sent_bill(db, bazaar.a_id, date(2026, 9, 1), total=2 * fee)
    assert bazaar.a.get("/seller/owed").json()["credit_santim"] == 0
    minus = SellerBill(
        seller_id=uuid.UUID(bazaar.a_id), month=date(2026, 10, 1), status="draft", sales_santim=0,
        fees_santim=0, reversals_santim=fee, credit_santim=0, total_santim=-fee,
    )  # fmt: skip
    db.add(minus)
    db.commit()
    owed = bazaar.a.get("/seller/owed").json()
    assert ([b["id"] for b in owed["bills"]], owed["credit_santim"]) == ([str(bill)], fee)
