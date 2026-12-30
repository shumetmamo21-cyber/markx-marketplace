"""D-193: the drafts of one month go out together, with what each asks for as staff have read it; and the
list of bills goes on.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.billing.models import SellerBill
from markx.core import settings_store
from markx.notifications.models import Notification
from tests.api.test_d175_a_shop_pays_its_bill import FEE, NOVEMBER, OCTOBER, _draft
from tests.bazaar import A_PHONE, B_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client
from tests.money import say_where_shops_pay


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    made = Bazaar(db)
    say_where_shops_pay(db)
    return made


@pytest.fixture
def finance(db: Session, bazaar: Bazaar) -> ApiClient:
    return staff_client(db, "0911000770", StaffRole.FINANCE)


def _drafts(finance: ApiClient, month: date | None = None) -> dict[str, Any]:
    answer = finance.get("/admin/bills/drafts", params={"month": str(month)} if month else {})
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _send(finance: ApiClient, drafts: list[dict[str, Any]]) -> Any:
    return finance.post(
        "/admin/bills/send",
        json={"bills": [{"id": one["id"], "asks_santim": one["asks_santim"]} for one in drafts]},
    )


def _statuses(db: Session) -> dict[str, str]:
    db.rollback()
    return {
        str(id_): status for id_, status in db.execute(select(SellerBill.id, SellerBill.status))
    }


def test_staff_see_all_drafts_of_a_month_and_send_them_with_one_press(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    a, b = _draft(db, bazaar.a_id), _draft(db, bazaar.b_id, total=20_000)
    later = _draft(db, bazaar.a_id, NOVEMBER)
    page = _drafts(finance)
    assert (page["month"], page["months"]) == (str(OCTOBER), [str(OCTOBER), str(NOVEMBER)])
    assert [(one["id"], one["shop_name"], one["asks_santim"], one["own"]) for one in page["drafts"]] == [
        (a, "Alpha", FEE, False), (b, "Beta", 20_000, False),
    ]  # fmt: skip
    assert page["payment_details"]
    sent = _send(finance, page["drafts"])
    assert sent.json() == {"sent": 2, "refused": []}
    assert _statuses(db) == {a: "sent", b: "sent", later: "draft"}
    # Each as if it had been sent alone: a due day, a line in the log, and its shop is told.
    for bill in (a, b):
        one = finance.get(f"/admin/bills/{bill}").json()["bill"]
        assert one["due_at"] is not None
    logged = select(func.count()).select_from(AuditLog).where(AuditLog.action == "bill.sent")
    told = (
        select(func.count()).select_from(Notification).where(Notification.template == "bill.sent")
    )
    assert (db.scalar(logged), db.scalar(told)) == (2, 2)
    # The same press once more, because the answer was lost: nobody is told twice.
    again = _send(finance, page["drafts"]).json()
    assert (again["sent"], {one["code"] for one in again["refused"]}) == (0, {"bill_not_draft"})
    db.rollback()
    assert (db.scalar(logged), db.scalar(told)) == (2, 2)
    assert _drafts(finance)["month"] == str(NOVEMBER)
    assert _drafts(finance, OCTOBER)["drafts"] == []


def test_what_is_left_out_stays_a_draft(bazaar: Bazaar, db: Session, finance: ApiClient) -> None:
    a, b = _draft(db, bazaar.a_id), _draft(db, bazaar.b_id)
    drafts = [one for one in _drafts(finance)["drafts"] if one["id"] != b]
    assert _send(finance, drafts).json()["sent"] == 1
    assert _statuses(db) == {a: "sent", b: "draft"}


def test_one_that_asks_for_something_else_by_now_is_not_sent_unread(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    earlier = _draft(db, bazaar.a_id)
    finance.post(f"/admin/bills/{earlier}/send")
    a, b = _draft(db, bazaar.a_id, NOVEMBER), _draft(db, bazaar.b_id, NOVEMBER)
    read = _drafts(finance)["drafts"]
    # Meanwhile the shop pays too much for the bill before: it comes off this one.
    paid = finance.post(
        f"/admin/bills/{earlier}/paid",
        json={"method": "telebirr", "amount_santim": FEE + 10_000, "seen_santim": 0},
    )
    assert paid.status_code == 200, paid.text
    answer = _send(finance, read).json()
    assert answer == {"sent": 1, "refused": [{"id": a, "code": "bill_asks_changed"}]}
    assert _statuses(db) == {earlier: "paid", a: "draft", b: "sent"}
    again = _drafts(finance)["drafts"]
    assert [(one["total_santim"], one["asks_santim"]) for one in again] == [(FEE, FEE - 10_000)]
    assert _send(finance, again).json()["sent"] == 1
    assert finance.get(f"/admin/bills/{a}").json()["bill"]["left_santim"] == FEE - 10_000


def test_nobody_sends_the_bill_of_their_own_shop_with_the_others(
    bazaar: Bazaar, db: Session
) -> None:
    from sqlalchemy import update

    from markx.accounts.models import StaffMember, User

    owner = staff_client(db, "0911000771", StaffRole.FINANCE)
    a, b = _draft(db, bazaar.a_id), _draft(db, bazaar.b_id)
    # The same person owns Alpha.
    from markx.sellers.models import SellerMember

    person = db.scalar(select(StaffMember.user_id).join(User).where(User.phone == "+251911000771"))
    db.execute(
        update(SellerMember)
        .where(SellerMember.seller_id == uuid.UUID(bazaar.a_id))
        .values(user_id=person)
    )
    db.commit()
    page = _drafts(owner)["drafts"]
    assert [one["own"] for one in page] == [True, False]
    answer = _send(owner, page).json()
    assert (answer["sent"], [one["id"] for one in answer["refused"]]) == (1, [a])
    assert _statuses(db) == {a: "draft", b: "sent"}


def test_nothing_goes_out_while_nobody_knows_where_to_pay(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    settings_store.set_setting(db, "billing.markx_payment_details", "")
    db.commit()
    a, free = _draft(db, bazaar.a_id), _draft(db, bazaar.b_id, total=0)
    page = _drafts(finance)
    assert page["payment_details"] is None
    answer = _send(finance, page["drafts"]).json()
    # What asks for nothing may go.
    assert answer == {"sent": 1, "refused": [{"id": a, "code": "bill_nowhere_to_pay"}]}
    assert _statuses(db) == {a: "draft", free: "paid"} or _statuses(db)[free] != "draft"


def test_who_may_and_how_many_at_once(bazaar: Bazaar, db: Session, finance: ApiClient) -> None:
    a = _draft(db, bazaar.a_id)
    for phone, role in (("0911000772", StaffRole.SUPPORT), ("0911000773", StaffRole.CATALOGUE)):
        nobody = staff_client(db, phone, role)
        assert nobody.get("/admin/bills/drafts").status_code == 403
        assert _send(nobody, [{"id": a, "asks_santim": FEE}]).status_code == 403
    assert ApiClient().get("/admin/bills/drafts").status_code == 401
    assert _send(finance, []).status_code == 422
    some = [{"id": str(uuid.uuid4()), "asks_santim": 0} for _ in range(26)]
    assert _send(finance, some).status_code == 422
    unknown = _send(finance, some[:1]).json()
    assert unknown == {"sent": 0, "refused": [{"id": some[0]["id"], "code": "bill_not_found"}]}


def test_the_list_of_bills_goes_on(bazaar: Bazaar, db: Session, finance: ApiClient) -> None:
    for month in range(1, 8):
        _draft(db, bazaar.a_id, date(2026, month, 1))
    listed = lambda limit: finance.get("/admin/bills", params={"limit": limit}).json()  # noqa: E731
    first, all_ = listed(3), listed(7)
    assert ([one["month"] for one in first["bills"]], first["more"]) == (
        ["2026-07-01", "2026-06-01", "2026-05-01"], True,
    )  # fmt: skip
    assert (len(all_["bills"]), all_["more"]) == (7, False)
    assert listed(201)["more"] is False
    assert error_code(finance.get("/admin/bills/not-a-bill")) != ""
    _ = (A_PHONE, B_PHONE, datetime, UTC)
