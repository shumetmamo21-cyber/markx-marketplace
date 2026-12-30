"""D-176: the goods came, and they are wrong. A buyer, with an account or as a guest, reports it; the
shop offers another piece, a part of the money or all of it; the buyer says yes or no; what was agreed
happens; and staff have only what the two do not settle.

Every test here fails on the code before D-176."""

from __future__ import annotations

import csv
import io
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.admin import goals
from markx.audit.models import AuditLog
from markx.core.security import decrypt_text
from markx.notifications import order_email, order_email_texts
from markx.notifications.models import Notification
from markx.ops import checks, staff_news
from markx.ops.models import StaffEvent, StaffNotice, StaffNoticeEvent
from markx.orders import settling
from markx.orders.models import OrderItem, SellerOrder
from markx.payments.models import CommissionRule, FeeCharge
from markx.trust.models import DisputeCase, DisputeReplacedItem
from markx.worker import outbox
from tests.api.test_d108_guest_checkout import _guest_order, _split
from tests.api.test_d115_digital import Bought, _digital, _upload
from tests.api.test_disputes import Delivered
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    checkout,
    join_team,
    say_where_buyers_pay,
    staff_client,
)
from tests.standins.smtp import SmtpStandIn
from tests.unit.test_images import phone_jpeg

WRONG = {"problem_type": "damaged", "description": "The screen is cracked."}
PIECE, PART, ALL = {"way": "another_piece"}, {"way": "part_back", "amount_santim": 700_000}, {"way": "all_back"}  # fmt: skip
PRICE = 3_700_000  # two phones of 18,500 birr


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    market = Bazaar(db)
    db.add(
        CommissionRule(
            scope="category", payment_kind="direct",
            category_id=uuid.UUID(market.catalog["phones"]), rate_bps=300,
        )
    )  # fmt: skip
    db.commit()
    return market


@pytest.fixture
def d(bazaar: Bazaar) -> Delivered:
    return Delivered(bazaar)


def _report(d: Delivered, **more: Any) -> Any:
    return d.buyer.post(f"{d.mine}/problem", json={**WRONG, **more})


def _offer(bazaar: Bazaar, d: Delivered, body: dict[str, Any]) -> Any:
    return bazaar.a.post(f"{d.seller}/problem/answer", json=body)


def _yes(d: Delivered, yes: bool = True, number: int | None = None, **more: Any) -> Any:
    number = number or d.part()["problem"]["offer"]["number"]
    return d.buyer.post(
        f"{d.mine}/problem/answer", json={"yes": yes, "offer_number": number, **more}
    )


def _done(bazaar: Bazaar, d: Delivered, **body: Any) -> Any:
    return bazaar.a.post(f"{d.seller}/problem/done", json=body)


def _there(d: Delivered, yes: bool = True) -> Any:
    return d.buyer.post(f"{d.mine}/problem/done", json={"yes": yes})


def _agreed(bazaar: Bazaar, d: Delivered, way: dict[str, Any], **report: Any) -> None:
    assert _report(d, **report).status_code == 200
    offered = _offer(bazaar, d, way)
    assert offered.status_code == 200, offered.text
    assert _yes(d).status_code == 200


def _settled(bazaar: Bazaar, d: Delivered, way: dict[str, Any]) -> dict[str, Any]:
    _agreed(bazaar, d, way)
    assert _done(bazaar, d).status_code == 200
    ended = _there(d)
    assert ended.status_code == 200, ended.text
    return dict(ended.json()["seller_orders"][0])


def _told(db: DbSession) -> Counter[str]:
    db.rollback()
    return Counter(db.scalars(select(Notification.template)))


def _clock(db: DbSession, **later: float) -> int:
    db.rollback()
    moved = settling.move_on(db, datetime.now(UTC) + timedelta(**later))
    db.commit()
    return moved


def _with_staff(bazaar: Bazaar) -> list[str]:
    return [one["staff_why"] for one in bazaar.staff.get("/admin/orders/problems").json()]


# -- the ways that shop and buyer agree on ----------------------------------------------------------


def test_a_part_of_the_money_and_the_fee_is_on_what_the_shop_keeps(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    item = d.part()["items"][0]["id"]
    assert bazaar.a.post(f"{d.seller}/payment", json={"method": "cash"}).status_code == 200
    reported = _report(d, wish="part_back", goods={item: 1})
    assert reported.status_code == 200, reported.text
    problem = reported.json()["seller_orders"][0]["problem"]
    assert (problem["stage"], problem["wish"], problem["offer"]) == ("shop", "part_back", None)
    assert problem["goods"] == [{"order_item_id": item, "quantity": 1}]
    # The shop reads the same, and that another piece would be there.
    seen = bazaar.a.get(d.seller).json()["problem"]
    assert (seen["stage"], seen["wish"], seen["piece_left"]) == ("shop", "part_back", True)
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["orders"]["problems"] == 1
    assert goals.first_goal(db).orders.have == 0  # an open problem does not count

    offered = _offer(bazaar, d, {**PART, "reason": "For the scratch."})
    assert offered.status_code == 200, offered.text
    assert (offered.json()["problem"]["stage"], offered.json()["problem"]["status"]) == (
        "buyer", "seller_responded",
    )  # fmt: skip
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["orders"]["problems"] == 0
    offer = d.part()["problem"]["offer"]
    assert (offer["way"], offer["amount_santim"], offer["reason"], offer["number"]) == (
        "part_back", 700_000, "For the scratch.", 1,
    )  # fmt: skip
    agreed = _yes(d).json()["seller_orders"][0]["problem"]
    assert (agreed["stage"], agreed["settled_by"]) == ("doing", "both")
    days = datetime.fromisoformat(agreed["do_by"]) - datetime.now(UTC)
    assert timedelta(days=4, hours=23) < days <= timedelta(days=5)
    # What was agreed waits for the shop on its first page too; nothing completed yet.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["orders"]["problems"] == 1
    assert d.part()["status"] == "disputed"
    assert _done(bazaar, d).json()["problem"]["stage"] == "check"
    ended = _there(d).json()["seller_orders"][0]

    assert (ended["status"], ended["given_back_santim"]) == ("completed", 700_000)
    problem = ended["problem"]
    assert (problem["stage"], problem["status"], problem["decision"], problem["done_by"]) == (
        "done", "resolved", "part_back", "buyer",
    )  # fmt: skip
    # 3% of what the shop keeps: 30,000 birr.
    db.rollback()
    (charge,) = db.scalars(select(FeeCharge))
    assert (charge.item_value_santim, charge.amount_santim) == (PRICE - 700_000, 90_000)
    assert bazaar.a.get(d.seller).json()["fee_santim"] == 90_000
    assert stock(db, bazaar.a128["id"]) == (3, 0)
    assert_stock_is_consistent(db)
    # Nobody of MarkX had anything to do, and everything tells the same end.
    assert db.scalar(select(func.count()).select_from(StaffEvent).where(
        StaffEvent.kind == "problem_reported")) == 0  # fmt: skip
    assert goals.first_goal(db).orders.have == 1
    sales = bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["sales"]
    assert sales == {"completed": 1, "value_santim": PRICE - 700_000}
    figures = bazaar.a.get(f"/seller/{bazaar.a_id}/performance").json()
    assert (figures["completed_value_santim"], figures["problems_settled"]) == (PRICE - 700_000, 1)
    desk = bazaar.staff.get("/admin/dashboard").json()
    assert desk["completed_value_santim"] == PRICE - 700_000
    row = _file(bazaar, "seller-orders")[0]
    assert (row["given_back_etb"], row["problem"], row["problem_ended"], row["fee_etb"]) == (
        "7000.00", "damaged", "part_back", "900.00",
    )  # fmt: skip
    assert _file(bazaar, "fees")[0]["item_value_etb"] == "30000.00"
    review = d.buyer.post(
        f"/me/orders/{d.order_id}/items/{item}/review",
        json={"product_rating": 4, "seller_rating": 5, "body": ""},
    )
    assert review.status_code in (200, 201), review.text
    assert not [one for one in checks.fees_and_ledger(db, datetime.now(UTC)) if one]
    told = _told(db)
    assert {k: v for k, v in told.items() if "problem" in k or k.startswith("order.completed")} == {
        "order.problem_reported": 1, "order.problem_reported_for_seller": 1, "order.problem_offer": 1,
        "order.problem_agreed_for_seller": 1, "order.problem_is_it_there": 1,
        "order.problem_settled": 1, "order.problem_settled_for_seller": 1,
    }  # fmt: skip


def _file(bazaar: Bazaar, kind: str) -> list[dict[str, str]]:
    today = datetime.now(UTC).date()
    days = {
        "first_day": (today - timedelta(days=1)).isoformat(),
        "last_day": (today + timedelta(days=1)).isoformat(),
    }
    made = bazaar.staff.get(f"/admin/exports/{kind}", params=days)
    assert made.status_code == 200, made.text
    return list(csv.DictReader(io.StringIO(made.content.decode("utf-8-sig"))))


def test_all_the_money_and_the_goods_come_back_and_are_sold_again_only_when_they_are_good(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    ended = _settled(bazaar, d, {**ALL, "goods_back": True})
    assert (ended["status"], ended["given_back_santim"]) == ("refunded", ended["total_santim"])
    assert ended["problem"]["offer"]["amount_santim"] == ended["total_santim"]  # with the delivery
    assert (ended["problem"]["decision"], ended["problem"]["offer"]["goods_back"]) == (
        "seller_refunded", True,
    )  # fmt: skip
    db.rollback()
    assert db.scalar(select(func.count()).select_from(FeeCharge)) == 0
    # Off the count, until the shop has looked at them.
    assert stock(db, bazaar.a128["id"]) == (3, 0)
    assert bazaar.a.get(d.seller).json()["problem"]["goods_to_look_at"] is True
    item = ended["items"][0]["id"]
    other = {"order_item_ids": [str(uuid.uuid4())]}
    assert (
        error_code(bazaar.a.post(f"{d.seller}/problem/goods-good", json=other)) == "problem_items"
    )
    for _ in range(2):  # the press that comes twice puts them there once
        good = bazaar.a.post(f"{d.seller}/problem/goods-good", json={"order_item_ids": [item]})
        assert good.status_code == 200, good.text
        assert stock(db, bazaar.a128["id"]) == (5, 0)
    assert good.json()["problem"]["goods_to_look_at"] is False
    assert_stock_is_consistent(db)
    assert db.scalar(text("select reason from inventory_movements where delta_on_hand > 0 "
                          "order by created_at desc limit 1")) == "returned"  # fmt: skip
    row = _file(bazaar, "seller-orders")[0]
    assert (row["status"], row["problem_ended"], row["fee_etb"]) == ("refunded", "seller_refunded", "")  # fmt: skip


def test_goods_that_are_not_good_or_did_not_come_back_are_not_sold_again(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    _settled(bazaar, d, {**ALL, "goods_back": True})
    none = bazaar.a.post(f"{d.seller}/problem/goods-good", json={"order_item_ids": []})
    assert none.json()["problem"]["goods_to_look_at"] is False
    assert stock(db, bazaar.a128["id"]) == (3, 0)
    other = Delivered(bazaar)
    _settled(bazaar, other, ALL)
    refused = bazaar.a.post(f"{other.seller}/problem/goods-good", json={"order_item_ids": []})
    assert (refused.status_code, error_code(refused)) == (409, "goods_not_back")
    assert stock(db, bazaar.a128["id"]) == (1, 0)
    assert_stock_is_consistent(db)


def test_another_piece_leaves_the_stock_and_the_fee_is_charged_once(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    item = d.part()["items"][0]["id"]
    assert _report(d, wish="another_piece", goods={item: 1}).status_code == 200
    assert stock(db, bazaar.a128["id"]) == (5, 2)
    assert _offer(bazaar, d, PIECE).status_code == 200
    # Held from now on: nobody else buys it.
    assert stock(db, bazaar.a128["id"]) == (5, 3)
    assert_stock_is_consistent(db)
    # The shop thinks better of it: the piece is free again, and held once more.
    assert _offer(bazaar, d, PART).status_code == 200
    assert stock(db, bazaar.a128["id"]) == (5, 2)
    assert _offer(bazaar, d, PIECE).status_code == 200
    assert stock(db, bazaar.a128["id"]) == (5, 3)
    assert d.part()["problem"]["offer"]["number"] == 3
    assert _yes(d).status_code == 200
    assert _done(bazaar, d).status_code == 200
    ended = _there(d).json()["seller_orders"][0]
    assert (ended["status"], ended["given_back_santim"]) == ("completed", 0)
    assert ended["problem"]["decision"] == "another_piece"
    assert stock(db, bazaar.a128["id"]) == (2, 0)
    assert_stock_is_consistent(db)
    db.rollback()
    (charge,) = db.scalars(select(FeeCharge))
    assert (charge.item_value_santim, charge.amount_santim) == (PRICE, 111_000)


def test_another_piece_is_not_offered_when_none_is_left(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200  # both of them are wrong
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], 2)  # five there were: one is left
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201
    assert bazaar.a.get(d.seller).json()["problem"]["piece_left"] is False
    refused = _offer(bazaar, d, PIECE)
    assert (refused.status_code, error_code(refused)) == (409, "no_piece_left")
    assert stock(db, bazaar.a128["id"]) == (5, 4)
    assert d.part()["problem"]["stage"] == "shop"
    staff = {"decision": "another_piece", "reason": "It is broken.", "happened": False}
    refused = bazaar.staff.post(f"{d.admin}/resolve-problem", json=staff)
    assert error_code(refused) == "no_piece_left"
    assert _offer(bazaar, d, ALL).status_code == 200
    assert_stock_is_consistent(db)


# -- no, and silence --------------------------------------------------------------------------------


def test_the_shop_does_not_agree_and_staff_decide(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert _with_staff(bazaar) == []
    between = bazaar.staff.get("/admin/orders/problems", params={"between_them": True}).json()
    assert [(one["seller_order_id"], one["stage"]) for one in between] == [(d.so_id, "shop")]
    assert between[0]["act_by"] == d.part()["problem"]["answer_due_at"]
    assert error_code(_offer(bazaar, d, {"way": "none"})) == "problem_reason"
    no = {"way": "none", "reason": "It was whole when we gave it."}
    assert _offer(bazaar, d, no).status_code == 200
    assert _offer(bazaar, d, no).status_code == 200  # the same press again
    assert _with_staff(bazaar) == ["disagrees"]
    problem = d.part()["problem"]
    assert (problem["stage"], problem["offer"]["way"], problem["offer"]["reason"]) == (
        "staff", "none", "It was whole when we gave it.",
    )  # fmt: skip
    due = datetime.fromisoformat(problem["decision_due_at"]) - datetime.now(UTC)
    assert timedelta(hours=47) < due <= timedelta(hours=48)
    assert error_code(_offer(bazaar, d, ALL)) == "problem_answer_over"
    assert error_code(_yes(d)) == "problem_offer_changed"
    told = _told(db)
    assert (told["order.problem_not_agreed"], told["order.problem_offer"]) == (1, 0)
    # Staff find a way between them, and the shop has to do it.
    body = {"decision": "part_back", "amount_santim": 500_000, "reason": "The scratch is there.",
            "happened": False}  # fmt: skip
    missing = bazaar.staff.post(f"{d.admin}/resolve-problem", json={**body, "amount_santim": None})
    assert error_code(missing) == "problem_amount"
    decided = bazaar.staff.post(f"{d.admin}/resolve-problem", json=body)
    assert decided.status_code == 200, decided.text
    problem = d.part()["problem"]
    assert (problem["stage"], problem["settled_by"], problem["decision"]) == (
        "doing",
        "staff",
        None,
    )
    assert d.part()["status"] == "disputed"
    assert _with_staff(bazaar) == []
    assert _done(bazaar, d).status_code == 200
    ended = _there(d).json()["seller_orders"][0]
    assert (ended["status"], ended["given_back_santim"]) == ("completed", 500_000)
    assert ended["problem"]["decision_reason"] == "The scratch is there."
    told = _told(db)
    assert (told["order.problem_decided"], told["order.problem_decided_for_seller"]) == (1, 1)


def test_the_buyer_says_no_with_a_word(bazaar: Bazaar, db: DbSession, d: Delivered) -> None:
    assert _report(d).status_code == 200
    assert _offer(bazaar, d, PIECE).status_code == 200
    no = _yes(d, yes=False, words="I do not want another one of these.")
    assert no.status_code == 200, no.text
    problem = no.json()["seller_orders"][0]["problem"]
    assert (problem["stage"], problem["staff_why"]) == ("staff", "buyer_no")
    assert problem["messages"][-1]["body"] == "I do not want another one of these."
    assert _yes(d, yes=False, number=1, words="Again").status_code == 200  # the same press again
    assert len(d.part()["problem"]["messages"]) == 1
    assert _with_staff(bazaar) == ["buyer_no"]
    assert _told(db)["order.problem_with_staff_for_seller"] == 1
    # The money is there already, staff find: it ends at once, and the piece is free again.
    assert stock(db, bazaar.a128["id"]) == (5, 4)
    body = {"decision": "seller_refunded", "reason": "Paid back by telebirr."}
    assert bazaar.staff.post(f"{d.admin}/resolve-problem", json=body).status_code == 200
    part = d.part()
    assert (part["status"], part["problem"]["done_by"], part["given_back_santim"]) == (
        "refunded", "staff", part["total_santim"],
    )  # fmt: skip
    assert stock(db, bazaar.a128["id"]) == (3, 0)
    assert_stock_is_consistent(db)


def test_a_shop_that_says_nothing_is_reminded_once_and_then_staff_decide(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert _clock(db, hours=23) == 0
    assert _clock(db, hours=25) == 1
    assert _clock(db, hours=47) == 0
    assert _told(db)["order.problem_reminder_for_seller"] == 1
    assert _clock(db, hours=49) == 1
    assert _with_staff(bazaar) == ["no_answer"]
    told = _told(db)
    assert (told["order.problem_with_staff"], told["order.problem_with_staff_for_seller"]) == (1, 1)
    assert _clock(db, days=30) == 0  # staff have it now, and no clock ends it


def test_a_buyer_who_says_nothing_to_the_offer_is_asked_once_more_and_then_staff_decide(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert _offer(bazaar, d, PART).status_code == 200
    assert _clock(db, days=1, hours=23) == 0
    assert _clock(db, days=2, hours=1) == 1
    assert _clock(db, days=3) == 0
    assert _told(db)["order.problem_offer_again"] == 1
    assert _clock(db, days=3, hours=2) == 1
    assert _with_staff(bazaar) == ["buyer_silent"]


def test_a_buyer_who_says_nothing_agrees_that_it_is_there(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    _agreed(bazaar, d, PART)
    assert _done(bazaar, d).status_code == 200
    # Also when the worker rested for long: asked once more first, and then a day.
    assert _clock(db, days=9) == 1
    assert d.part()["status"] == "disputed"
    assert _told(db)["order.problem_is_it_there_again"] == 1
    assert _clock(db, days=9, hours=23) == 0
    assert _clock(db, days=10, hours=1) == 1
    part = d.part()
    assert (part["status"], part["problem"]["done_by"], part["given_back_santim"]) == (
        "completed", "time", 700_000,
    )  # fmt: skip
    assert _told(db)["order.problem_settled"] == 1


def test_a_shop_that_does_not_do_what_was_agreed_stands_with_staff_and_may_still_do_it(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert error_code(_done(bazaar, d)) == "problem_not_found"
    assert _report(d).status_code == 200
    assert error_code(_done(bazaar, d)) == "problem_nothing_to_do"
    assert error_code(_there(d)) == "problem_nothing_to_confirm"
    assert _offer(bazaar, d, ALL).status_code == 200
    assert _yes(d).status_code == 200
    assert _yes(d, number=1).status_code == 200  # the same press again
    assert error_code(_there(d, yes=False)) == "problem_nothing_to_confirm"
    assert _clock(db, days=4, hours=23) == 0
    assert _clock(db, days=5, hours=1) == 1
    assert _with_staff(bazaar) == ["not_done"]
    # It stands on the shop's first page all the same.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["orders"]["problems"] == 1
    # Late, and done all the same: the buyer is asked.
    assert _done(bazaar, d).status_code == 200
    assert _with_staff(bazaar) == []
    assert _there(d, yes=False).status_code == 200
    assert _there(d, yes=False).status_code == 200
    assert _with_staff(bazaar) == ["buyer_says_not"]
    assert _told(db)["order.problem_not_there_for_seller"] == 1
    # The shop cannot say it over the buyer's "not yet"; a buyer who has it now ends it.
    assert error_code(_done(bazaar, d)) == "problem_nothing_to_do"
    assert _there(d).json()["seller_orders"][0]["status"] == "refunded"
    assert _there(d).status_code == 200  # the same press again
    assert _told(db)["order.problem_settled"] == 1


def test_a_fake_and_goods_that_never_came_go_to_staff_at_once(
    bazaar: Bazaar, db: DbSession
) -> None:
    for kind in ("suspected_fake", "not_received"):
        d = Delivered(bazaar)
        reported = _report(d, problem_type=kind)
        problem = reported.json()["seller_orders"][0]["problem"]
        assert (problem["stage"], problem["staff_why"], problem["answer_due_at"]) == (
            "staff", "kind", None,
        )  # fmt: skip
        assert error_code(_offer(bazaar, d, ALL)) == "problem_answer_over"
    assert _with_staff(bazaar) == ["kind", "kind"]
    db.rollback()
    assert db.scalar(select(func.count()).select_from(StaffEvent).where(
        StaffEvent.kind == "problem_reported")) == 2  # fmt: skip


def test_the_buyer_answers_the_offer_that_they_have_read(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert _offer(bazaar, d, PART).status_code == 200
    assert _offer(bazaar, d, PART).json()["problem"]["offer"]["number"] == 1  # the same, once
    assert _offer(bazaar, d, {**PART, "amount_santim": 100}).status_code == 200
    stale = _yes(d, number=1)
    assert (stale.status_code, error_code(stale)) == (409, "problem_offer_changed")
    assert d.part()["problem"]["stage"] == "buyer"
    for amount in (PRICE, PRICE + 1):  # all of it is another way
        refused = _offer(bazaar, d, {**PART, "amount_santim": amount})
        assert error_code(refused) == "problem_amount"
    assert error_code(_offer(bazaar, d, {"way": "part_back"})) == "problem_amount"


# -- a guest -------------------------------------------------------------------------------------------


class Guest:
    """A guest's order from Alpha, handed over."""

    def __init__(self, bazaar: Bazaar, **more: Any) -> None:
        _, placed = _guest_order(bazaar, quantity=2, **more)
        self.route, self.link = _split(placed["tracking_path"])
        self.so_id = self.view()["id"]
        self.shop = f"/seller/{bazaar.a_id}/orders/{self.so_id}"
        for step in ("confirm", "ready", "dispatch"):
            assert bazaar.a.post(f"{self.shop}/{step}", json={}).status_code == 200
        code = self.view()["handover_code"]
        assert bazaar.a.post(f"{self.shop}/handover", json={"code": code}).status_code == 200

    def view(self) -> dict[str, Any]:
        page = ApiClient().get(self.route, params={**self.link, "lang": "en"})
        assert page.status_code == 200, page.text
        return dict(page.json()["seller_orders"][0])

    def act(self, step: str = "", **body: Any) -> Any:
        return ApiClient().post(
            f"{self.route}/seller-orders/{self.so_id}/problem{step}", params=self.link, json=body
        )


@pytest.mark.usefixtures("email_on")
def test_a_guest_reports_and_settles_a_problem_on_the_page_of_the_order(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    guest = Guest(bazaar)
    assert guest.view()["can_report_problem"] is True
    # Where the guest keeps the order, the answer comes too (D-167).
    kept = ApiClient().post(
        f"{guest.route}/keep/email",
        params=guest.link,
        json={"email": "guest@example.com", "language": "en"},
    )
    assert kept.status_code == 200, kept.text
    item = guest.view()["items"][0]["id"]
    reported = guest.act(**WRONG, wish="part_back", goods={item: 2})
    assert reported.status_code == 200, reported.text
    assert reported.headers["cache-control"] == "no-store"
    assert guest.view()["problem"]["stage"] == "shop"
    assert guest.act("/messages", body="It is on the left side.").status_code == 200
    key = {"idempotency_key": "one-and-the-same-key-1"}
    for _ in range(2):
        assert guest.act("/messages", body="And at the back.", **key).status_code == 200
    seen = bazaar.a.get(guest.shop).json()["problem"]
    assert [(m["author_type"], m["body"]) for m in seen["messages"]] == [
        ("buyer", "It is on the left side."), ("buyer", "And at the back."),
    ]  # fmt: skip
    # A photo, which opens with the order's own link and with no other one.
    photos = f"{guest.route}/seller-orders/{guest.so_id}/problem/photos"
    added = ApiClient().post(photos, params=guest.link, files={"file": ("a.jpg", phone_jpeg())})
    assert added.status_code == 201, added.text
    url = added.json()["url"].removeprefix("/api/v1")
    assert ApiClient().get(url).status_code == 200
    assert ApiClient().get(url.split("?")[0], params={**guest.link, "signature": "x" * 43}).status_code == 404  # fmt: skip
    assert len(ApiClient().get(photos, params=guest.link).json()) == 1
    other = Guest(bazaar, phone="0911776655", ip="203.0.113.77")
    foreign = url.replace(guest.route.removeprefix("/track/"), other.route.removeprefix("/track/"))
    assert ApiClient().get(foreign.split("?")[0], params=other.link).status_code == 403
    assert len(bazaar.a.get(f"{guest.shop}/problem/photos").json()) == 1

    assert bazaar.a.post(f"{guest.shop}/problem/answer", json=PART).status_code == 200
    assert guest.act("/answer", yes=True, offer_number=1).status_code == 200
    assert bazaar.a.post(f"{guest.shop}/problem/done", json={}).status_code == 200
    ended = guest.act("/done", yes=True).json()["seller_orders"][0]
    assert (ended["status"], ended["given_back_santim"]) == ("completed", 700_000)
    db.rollback()
    case = db.scalar(select(DisputeCase))
    assert case is not None
    assert case.opened_by_user_id is None
    news = Counter(db.scalars(text("select template from kept_order_news")))
    steps = ("offer", "is_it_there", "settled")
    assert [news[f"order.problem_{step}"] for step in steps] == [1, 1, 1]
    outbox.drain(limit=None)
    said = [str(one.message["Subject"]) for one in mail_server.taken]
    assert any("the problem" in one.lower() and "is settled" in one for one in said), said
    # Nothing of it went to an account that has the number.
    assert not db.scalar(
        select(func.count()).select_from(Notification).where(
            Notification.template.in_([f"order.problem_{step}" for step in steps]))
    )  # fmt: skip


def test_the_link_of_a_signed_in_buyer_says_nothing_of_the_problem(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    path = d.buyer.get(f"/me/orders/{d.order_id}").json()["tracking_path"]
    route, link = _split(path)
    page = ApiClient().get(route, params=link).json()["seller_orders"][0]
    assert page["can_report_problem"] is False
    refused = ApiClient().post(f"{route}/seller-orders/{d.so_id}/problem", params=link, json=WRONG)
    assert refused.status_code == 404
    assert _report(d).status_code == 200
    assert ApiClient().get(route, params=link).json()["seller_orders"][0]["problem"] is None
    photos = ApiClient().get(f"{route}/seller-orders/{d.so_id}/problem/photos", params=link)
    assert photos.status_code == 404


# -- digital goods -------------------------------------------------------------------------------------


def _released(bazaar: Bazaar, kind: str) -> tuple[Bought, dict[str, Any]]:
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    listing = _digital(bazaar, kind)
    if kind == "file":
        assert _upload(bazaar, listing["product_id"], phone_jpeg(), "one.jpg").status_code == 200
    bought = Bought(bazaar, listing["offer_id"])
    keys = {"digital_keys": {bought.item_id: "OLD-KEY-1"}} if kind == "key" else {}
    assert bought.pay(**keys).status_code == 200
    return bought, listing


def test_a_key_that_does_not_work_gives_way_to_another_one(bazaar: Bazaar, db: DbSession) -> None:
    bought, _ = _released(bazaar, "key")
    unfit = bought.buyer.post(f"{bought.mine}/problem", json={**WRONG, "problem_type": "does_not_fit"})  # fmt: skip
    assert (unfit.status_code, error_code(unfit)) == (422, "problem_type_unfit")
    body = {**WRONG, "problem_type": "key_does_not_work", "wish": "another_piece"}
    assert bought.buyer.post(f"{bought.mine}/problem", json=body).status_code == 200
    assert bazaar.a.get(bought.shop).json()["problem"]["piece_left"] is True
    assert bazaar.a.post(f"{bought.shop}/problem/answer", json=PIECE).status_code == 200
    yes = {"yes": True, "offer_number": 1}
    assert bought.buyer.post(f"{bought.mine}/problem/answer", json=yes).status_code == 200
    missing = bazaar.a.post(f"{bought.shop}/problem/done", json={})
    assert (missing.status_code, error_code(missing)) == (422, "digital_key_required")
    assert bought.item()["digital_key"] == "OLD-KEY-1"
    keys = {"digital_keys": {bought.item_id: "NEW-KEY-2"}}
    assert bazaar.a.post(f"{bought.shop}/problem/done", json=keys).status_code == 200
    assert bought.item()["digital_key"] == "NEW-KEY-2"
    ended = bought.buyer.post(f"{bought.mine}/problem/done", json={"yes": True})
    assert ended.json()["seller_orders"][0]["status"] == "completed"
    # The first key is not lost, and stands nowhere to be read.
    db.rollback()
    assert db.scalar(text("select count(*) from dispute_replaced_items")) == 1
    assert "OLD-KEY-1" not in bazaar.a.get(bought.shop).text


def test_a_file_that_does_not_open_gives_way_to_the_new_one_of_the_listing(bazaar: Bazaar) -> None:
    bought, listing = _released(bazaar, "file")
    body = {**WRONG, "problem_type": "file_does_not_open"}
    assert bought.buyer.post(f"{bought.mine}/problem", json=body).status_code == 200
    # Goods do not come back from a download.
    offered = bazaar.a.post(f"{bought.shop}/problem/answer", json={**ALL, "goods_back": True})
    assert offered.json()["problem"]["offer"]["goods_back"] is False
    assert bazaar.a.post(f"{bought.shop}/problem/answer", json=PIECE).status_code == 200
    yes = {"yes": True, "offer_number": 2}
    assert bought.buyer.post(f"{bought.mine}/problem/answer", json=yes).status_code == 200
    same = bazaar.a.post(f"{bought.shop}/problem/done", json={})
    assert (same.status_code, error_code(same)) == (409, "digital_file_same")
    assert _upload(bazaar, listing["product_id"], phone_jpeg(orientation=1), "two.jpg").status_code == 200  # fmt: skip
    assert bought.item()["digital_file_name"] == "one.jpg"
    assert bazaar.a.post(f"{bought.shop}/problem/done", json={}).status_code == 200
    assert bought.item()["digital_file_name"] == "two.jpg"


def test_words_for_digital_goods_do_not_fit_others(bazaar: Bazaar, d: Delivered) -> None:
    for kind in ("file_does_not_open", "key_does_not_work"):
        assert error_code(_report(d, problem_type=kind)) == "problem_type_unfit"
    assert _report(d, problem_type="does_not_fit").status_code == 200


# -- who, and what is written down ---------------------------------------------------------------------


def test_only_the_shop_and_the_buyer_of_the_order_settle_it(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    for goods in ({str(uuid.uuid4()): 1}, {d.part()["items"][0]["id"]: 3}):
        assert error_code(_report(d, goods=goods)) == "problem_items"
    assert _report(d).status_code == 200
    theirs = f"/seller/{bazaar.b_id}/orders/{d.so_id}/problem"
    stranger, _ = bazaar.buyer()
    for route, body in (("answer", ALL), ("done", {}), ("goods-good", {"order_item_ids": []})):
        assert bazaar.b.post(f"{theirs}/{route}", json=body).status_code == 404
        assert bazaar.b.post(f"{d.seller}/problem/{route}", json=body).status_code == 404
        assert d.buyer.post(f"{d.seller}/problem/{route}", json=body).status_code == 404
    finance = ApiClient()
    finance.sign_in("0911000089")
    join_team(bazaar.a, bazaar.a_id, finance)
    db.execute(text("update seller_members set role = 'finance' where role = 'manager'"))
    db.commit()  # who handles no orders (C.3)
    assert finance.post(f"{d.seller}/problem/answer", json=ALL).status_code == 403
    assert _offer(bazaar, d, ALL).status_code == 200
    for route, body in (("answer", {"yes": True, "offer_number": 1}), ("done", {"yes": True})):
        assert stranger.post(f"{d.mine}/problem/{route}", json=body).status_code == 404
        assert ApiClient().post(f"{d.mine}/problem/{route}", json=body).status_code == 401
    catalogue = staff_client(db, "0911000301", StaffRole.CATALOGUE)
    body = {"decision": "part_back", "amount_santim": 5, "reason": "No."}
    assert catalogue.post(f"{d.admin}/resolve-problem", json=body).status_code == 403


def test_the_news_of_each_step_is_true_only_while_the_problem_stands_there(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    params = {"seller_order_id": d.so_id}
    steps = [one for one in order_email_texts.SUBJECTS if one.startswith("order.problem_")]
    assert len(steps) == 17

    def true() -> set[str]:
        db.rollback()
        now = datetime.now(UTC)
        return {
            one.removeprefix("order.problem_")
            for one in steps if order_email.still_true(db, one, params, now)
        } - {"settled", "settled_for_seller", "buyer_added", "seller_replied", "reported_for_seller"}  # fmt: skip

    assert _report(d).status_code == 200
    assert true() == {"reminder_for_seller"}
    assert _offer(bazaar, d, PART).status_code == 200
    assert true() == {"offer", "offer_again"}
    assert _yes(d).status_code == 200
    assert true() == {"agreed_for_seller", "decided", "decided_for_seller"}
    assert _done(bazaar, d).status_code == 200
    assert true() == {"is_it_there", "is_it_there_again"}
    assert _there(d, yes=False).status_code == 200
    assert true() == {"not_agreed", "with_staff", "with_staff_for_seller", "not_there_for_seller"}
    assert _there(d).status_code == 200
    assert true() == set()


def test_what_is_given_back_comes_off_the_goods_that_were_wrong_first(
    bazaar: Bazaar, db: DbSession
) -> None:
    """It matters where two lines pay different rates."""
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], 1)
    add_to_cart(buyer, bazaar.a256["id"], 1)
    order = checkout(buyer, address, {"alpha": "seller_rider"}).json()
    part = order["seller_orders"][0]
    _, large = sorted(part["items"], key=lambda one: one["line_total_santim"])
    # The larger one pays 10%, as another category would.
    db.execute(update(OrderItem).where(OrderItem.id == uuid.UUID(large["id"])).values(
        commission_bps=1_000, commission_rule_id=None))  # fmt: skip
    db.commit()
    shop, mine = (
        f"/seller/{bazaar.a_id}/orders/{part['id']}",
        f"/me/orders/{order['id']}/seller-orders/{part['id']}",
    )
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{shop}/{step}", json={}).status_code == 200
    code = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]["handover_code"]
    assert bazaar.a.post(f"{shop}/handover", json={"code": code}).status_code == 200
    body = {**WRONG, "goods": {large["id"]: 1}}
    assert buyer.post(f"{mine}/problem", json=body).status_code == 200
    offer = {"way": "part_back", "amount_santim": 1_000_000}
    assert bazaar.a.post(f"{shop}/problem/answer", json=offer).status_code == 200
    assert buyer.post(f"{mine}/problem/answer", json={"yes": True, "offer_number": 1}).status_code == 200  # fmt: skip
    # The buyer has it before the shop says so.
    assert buyer.post(f"{mine}/problem/done", json={"yes": True}).status_code == 200
    db.rollback()
    charge = db.scalar(select(FeeCharge))
    assert charge is not None
    # 3% of 18,500, and 10% of what is left of 21,000.
    assert charge.amount_santim == 55_500 + 110_000


def test_the_database_keeps_what_was_given_back_and_the_stages_right(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    for statement, why in (
        ("update seller_orders set given_back_santim = 5", "given_back_fits"),
        ("update dispute_cases set stage = 'done'", "done_is_resolved"),
        ("update dispute_cases set stage = 'doing'", "doing_was_settled"),
        ("update dispute_cases set stage = 'staff'", "staff_know_why"),
        ("update dispute_cases set way = 'part_back'", "part_has_an_amount"),
        ("update dispute_cases set goods_back = true, way = 'another_piece'", "goods_back_with"),
        ("delete from dispute_items", "permission denied"),
    ):
        with pytest.raises(DBAPIError, match=why):
            db.execute(text(statement))
        db.rollback()
    settled = _settled(bazaar, Delivered(bazaar), PART)
    assert settled["given_back_santim"] == 700_000
    with pytest.raises(DBAPIError, match="given_back_fits"):
        db.execute(
            update(SellerOrder).where(SellerOrder.id == uuid.UUID(settled["id"])).values(
                given_back_santim=PRICE)
        )  # fmt: skip
    db.rollback()
    # And the daily look finds a fee that is not on what the shop kept.
    db.execute(
        update(SellerOrder).where(SellerOrder.id == uuid.UUID(settled["id"])).values(
            given_back_santim=699_999)
    )  # fmt: skip
    found = checks.fees_and_ledger(db, datetime.now(UTC))
    assert any("what the shop kept" in one.summary for one in found)
    db.rollback()


# -- what the review found ---------------------------------------------------------------------------


def _decide(bazaar: Bazaar, d: Delivered, decision: str, **more: Any) -> Any:
    body = {"decision": decision, "reason": "We read both sides.", **more}
    answer = bazaar.staff.post(f"{d.admin}/resolve-problem", json=body)
    assert answer.status_code == 200, answer.text
    return answer


def _before_d176(d: Delivered, monkeypatch: pytest.MonkeyPatch, db: DbSession, so_id: str) -> None:
    """The case as the program of before D-176 writes it: without a word of which goods."""
    with monkeypatch.context() as old:
        old.setattr(settling, "_mark", lambda *_: None)
        assert _report(d).status_code == 200
    db.execute(update(DisputeCase).where(DisputeCase.seller_order_id == uuid.UUID(so_id)).values(
        answer_due_at=None))  # fmt: skip
    db.commit()


def test_a_problem_from_before_takes_all_goods_as_wrong(
    bazaar: Bazaar, db: DbSession, d: Delivered, monkeypatch: pytest.MonkeyPatch
) -> None:
    _before_d176(d, monkeypatch, db, d.so_id)
    assert _clock(db, days=1, hours=1) == 1  # the shop is reminded, as of any other
    _decide(bazaar, d, "another_piece")
    assert d.part()["problem"]["goods"] == [
        {"order_item_id": d.part()["items"][0]["id"], "quantity": 2}
    ]
    assert stock(db, bazaar.a128["id"]) == (1, 0)  # five, less two, less two more
    assert_stock_is_consistent(db)


def test_an_agreement_that_staff_end_was_not_settled_by_the_two(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    _agreed(bazaar, d, {**PART, "reason": "For the scratch."})
    paid = bazaar.a.post(f"{d.seller}/payment", json={"method": "cash"})
    assert paid.status_code == 200, paid.text
    assert _clock(db, days=5, hours=1) == 1
    _decide(bazaar, d, "no_action")
    problem = d.part()["problem"]
    assert (problem["settled_by"], problem["decision"], problem["decision_reason"]) == (
        None, "no_action", "We read both sides.",
    )  # fmt: skip
    assert d.part()["given_back_santim"] == 0
    figures = bazaar.a.get(f"/seller/{bazaar.a_id}/performance").json()
    assert (figures["problems_settled"], figures["completed_value_santim"]) == (0, PRICE)
    # A sale that was paid while the problem was open is one to MarkX's staff once it ends.
    db.rollback()
    assert db.scalar(select(func.count()).select_from(StaffEvent).where(
        StaffEvent.kind == "order_done"))  # fmt: skip


def test_what_the_shop_had_answered_stays_there_to_read(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert _offer(bazaar, d, {"way": "none", "reason": "It was whole."}).status_code == 200
    _decide(bazaar, d, "part_back", amount_santim=500_000, happened=False)
    assert _clock(db, days=5, hours=1) == 1
    problem = d.part()["problem"]
    assert problem["offer"]["way"] == "part_back"
    assert (problem["shop_answer"]["way"], problem["shop_answer"]["reason"]) == (
        "none", "It was whole.",
    )  # fmt: skip
    # Staff's own first decision is not the shop's answer.
    _decide(bazaar, d, "seller_refunded")
    assert d.part()["problem"]["shop_answer"]["reason"] == "It was whole."


def test_the_whole_answer_of_the_shop_is_kept_also_in_the_audit_log(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    _agreed(bazaar, d, {**ALL, "goods_back": True, "reason": "Bring them back."})
    _decide(bazaar, d, "no_action")
    kept = d.part()["problem"]["shop_answer"]
    assert (kept["way"], kept["goods_back"], kept["reason"]) == ("all_back", True, "Bring them back.")  # fmt: skip
    db.rollback()
    before = db.scalar(select(AuditLog.before).where(AuditLog.action == "dispute.resolve"))
    assert before == {
        "status": "disputed", "stage": "doing", "way": "all_back", "amount_santim": None,
        "way_reason": "Bring them back.", "goods_back": True, "settled_by": "both",
    }  # fmt: skip


def test_a_fake_that_the_older_program_wrote_down_goes_to_staff_too(
    bazaar: Bazaar, db: DbSession, d: Delivered, monkeypatch: pytest.MonkeyPatch
) -> None:
    _before_d176(d, monkeypatch, db, d.so_id)
    db.execute(update(DisputeCase).values(problem_type="suspected_fake"))
    db.commit()
    assert error_code(_offer(bazaar, d, ALL)) == "problem_answer_over"
    assert _clock(db) == 1
    assert _with_staff(bazaar) == ["kind"]


def test_a_paid_sale_that_ends_by_agreement_is_told_to_staff(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    _agreed(bazaar, d, PART)
    paid = bazaar.a.post(f"{d.seller}/payment", json={"method": "cash"})
    assert paid.status_code == 200, paid.text
    done = select(func.count()).select_from(StaffEvent).where(StaffEvent.kind == "order_done")
    db.rollback()
    assert db.scalar(done) == 0  # an open problem comes first
    assert _there(d).status_code == 200
    db.rollback()
    assert db.scalar(done) == 1


@pytest.mark.parametrize("decision", ["no_action", "part_back", "seller_refunded"])
def test_a_piece_that_was_held_is_free_again_with_any_other_end(
    bazaar: Bazaar, db: DbSession, d: Delivered, decision: str
) -> None:
    assert _report(d).status_code == 200
    assert _offer(bazaar, d, PIECE).status_code == 200
    assert stock(db, bazaar.a128["id"]) == (5, 4)
    more = {"amount_santim": 500_000} if decision == "part_back" else {}
    _decide(bazaar, d, decision, **more)
    assert stock(db, bazaar.a128["id"]) == (3, 0)
    assert_stock_is_consistent(db)


class TwoGoods(Delivered):
    """One of each of two offers of Alpha."""

    def __init__(self, bazaar: Bazaar) -> None:
        self.buyer, address = bazaar.buyer()
        for offer in (bazaar.a128, bazaar.a256):
            add_to_cart(self.buyer, offer["id"], 1)
        order = checkout(self.buyer, address, {"alpha": "seller_rider"}).json()
        self.order_id, self.so_id = order["id"], order["seller_orders"][0]["id"]
        self.seller = f"/seller/{bazaar.a_id}/orders/{self.so_id}"
        self.mine = f"/me/orders/{self.order_id}/seller-orders/{self.so_id}"
        self.admin = f"/admin/orders/seller-orders/{self.so_id}"
        for step in ("confirm", "ready", "dispatch"):
            assert bazaar.a.post(f"{self.seller}/{step}", json={}).status_code == 200
        code = self.part()["handover_code"]
        assert bazaar.a.post(f"{self.seller}/handover", json={"code": code}).status_code == 200


def test_one_of_two_goods_has_none_left(bazaar: Bazaar, db: DbSession) -> None:
    d = TwoGoods(bazaar)
    path = f"/seller/{bazaar.a_id}/offers/{bazaar.a256['id']}/stock"
    # None is left in the shop: the last one lies with its buyer (D-185).
    assert bazaar.a.put(path, json={"on_hand": 0}).status_code == 200
    assert _report(d).status_code == 200
    # Neither is held when one of them cannot be.
    assert error_code(_offer(bazaar, d, PIECE)) == "no_piece_left"
    assert (stock(db, bazaar.a128["id"]), stock(db, bazaar.a256["id"])) == ((5, 1), (1, 1))
    later = bazaar.staff.post(
        f"{d.admin}/resolve-problem",
        json={"decision": "another_piece", "reason": "Both.", "happened": False},
    )
    assert error_code(later) == "no_piece_left"
    # The buyer has both already: the one that the count knows of leaves it.
    _decide(bazaar, d, "another_piece")
    assert (stock(db, bazaar.a128["id"]), stock(db, bazaar.a256["id"])) == ((3, 0), (0, 0))
    assert_stock_is_consistent(db)


def test_a_changed_answer_gives_fresh_time_and_there_are_not_many(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert _offer(bazaar, d, PART).status_code == 200
    db.rollback()
    db.execute(update(DisputeCase).values(
        offered_at=datetime.now(UTC) - timedelta(days=2, hours=1)))  # fmt: skip
    db.commit()
    assert _clock(db) == 1  # the buyer was asked once more
    assert _offer(bazaar, d, ALL).status_code == 200
    # Asked once more after two days again, and not over a day after the first offer's question.
    assert _clock(db, days=1, hours=1) == 0
    assert _clock(db, days=2, hours=1) == 1
    for number in range(settling.ANSWERS_MAX - 2):
        changed = {**PART, "amount_santim": 100_000 + number}
        assert _offer(bazaar, d, changed).status_code == 200
    assert error_code(_offer(bazaar, d, ALL)) == "problem_answers_used"
    assert _told(db)["order.problem_offer"] == settling.ANSWERS_MAX
    # That it does not agree the shop can still say.
    assert _offer(bazaar, d, {"way": "none", "reason": "Now I think not."}).status_code == 200


def test_one_problem_that_cannot_go_on_does_not_stop_the_others(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    both = [Delivered(bazaar), Delivered(bazaar)]
    for one in both:
        assert _report(one).status_code == 200
    broken = min(both, key=lambda one: uuid.UUID(one.so_id))
    whole = settling._to_staff

    def fails(db: DbSession, part: SellerOrder, *more: Any) -> None:
        whole(db, part, *more)
        if str(part.id) == broken.so_id:
            db.execute(text("select 1 / 0"))

    with monkeypatch.context() as trouble:
        trouble.setattr(settling, "_to_staff", fails)
        assert _clock(db, days=2, hours=1) == 1
    assert [one.part()["problem"]["stage"] for one in both] == [
        "shop" if one is broken else "staff" for one in both
    ]
    assert _clock(db, days=2, hours=1) == 1


def test_staff_are_reminded_only_of_what_they_decide(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert bazaar.staff.get("/admin/dashboard").json()["problems_open"] == 0
    late = datetime.now(UTC) + timedelta(days=30)
    db.rollback()
    assert checks.overdue_problems(db, late) == []
    assert _offer(bazaar, d, {"way": "none", "reason": "It was whole."}).status_code == 200
    assert bazaar.staff.get("/admin/dashboard").json()["problems_open"] == 1
    db.rollback()
    assert [one.key for one in checks.overdue_problems(db, late)] == ["problems.overdue"]


def test_every_key_that_did_not_work_is_kept(bazaar: Bazaar, db: DbSession) -> None:
    bought, _ = _released(bazaar, "key")
    body = {**WRONG, "problem_type": "key_does_not_work"}
    assert bought.buyer.post(f"{bought.mine}/problem", json=body).status_code == 200
    assert bazaar.a.post(f"{bought.shop}/problem/answer", json=PIECE).status_code == 200
    yes = {"yes": True, "offer_number": 1}
    assert bought.buyer.post(f"{bought.mine}/problem/answer", json=yes).status_code == 200
    admin = f"/admin/orders/{bought.shop.split('/orders/')[1]}/resolve-problem".replace(
        "/orders/", "/orders/seller-orders/", 1
    )
    for number in (2, 3):
        keys = {"digital_keys": {bought.item_id: f"NEW-KEY-{number}"}}
        assert bazaar.a.post(f"{bought.shop}/problem/done", json=keys).status_code == 200
        assert bought.buyer.post(f"{bought.mine}/problem/done", json={"yes": False}).status_code == 200  # fmt: skip
        again = {"decision": "another_piece", "reason": "Another key.", "happened": False}
        assert bazaar.staff.post(admin, json=again).status_code == 200
    db.rollback()
    old = db.scalars(select(DisputeReplacedItem).order_by(DisputeReplacedItem.created_at)).all()
    assert [decrypt_text(one.key_encrypted) for one in old if one.key_encrypted] == [
        "OLD-KEY-1", "NEW-KEY-2",
    ]  # fmt: skip
    # Goods do not come back from a key, whatever staff mark.
    back = {"decision": "seller_refunded", "reason": "None works.", "goods_returned": True}
    ended = bazaar.staff.post(admin, json=back)
    assert ended.status_code == 200, ended.text
    assert bazaar.a.get(bought.shop).json()["problem"]["goods_to_look_at"] is False


def test_staff_hear_of_no_problem_that_the_two_settled_meanwhile(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    _agreed(bazaar, d, ALL)
    assert _clock(db, days=5, hours=1) == 1
    reader = uuid.UUID(bazaar.staff.get("/me").json()["id"])
    db.rollback()
    event = db.scalars(select(StaffEvent).where(StaffEvent.kind == "problem_reported")).one()
    notice = StaffNotice(user_id=reader, kind="at_once", day=datetime.now(UTC).date())
    db.add(notice)
    db.flush()
    db.add(StaffNoticeEvent(user_id=reader, notice_id=notice.id, event_id=event.id))
    db.commit()
    notice_id = notice.id

    def still() -> int:
        db.rollback()
        return len(staff_news._news(db, notice_id, reader, "operations"))

    assert still() == 1
    # Late, and done all the same: only the buyer has something to say now.
    assert _done(bazaar, d).status_code == 200
    assert still() == 0


# -- what the last check found (D-177) -----------------------------------------------------------------


def test_goods_that_came_back_wait_on_the_shops_first_page(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    def waiting() -> Any:
        return bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["orders"]

    assert _report(d).status_code == 200
    _decide(bazaar, d, "seller_refunded", goods_returned=True)
    assert (waiting()["problems"], waiting()["problem_first"]["seller_order_id"]) == (1, d.so_id)
    # None of them is an answer too, and a word of staff after it asks for nothing more.
    none = bazaar.a.post(f"{d.seller}/problem/goods-good", json={"order_item_ids": []})
    assert none.status_code == 200, none.text
    assert (waiting()["problems"], waiting()["problem_first"]) == (0, None)


def test_a_problem_that_ended_asks_nothing_of_the_shop(
    bazaar: Bazaar, db: DbSession, d: Delivered
) -> None:
    assert _report(d).status_code == 200
    assert _offer(bazaar, d, {"way": "none", "reason": "It was whole."}).status_code == 200
    more = d.buyer.post(f"{d.mine}/problem/messages", json={"body": "It was not."})
    assert more.status_code == 200, more.text
    first = f"/seller/{bazaar.a_id}/summary"
    assert bazaar.a.get(first).json()["orders"]["problems"] == 1
    _decide(bazaar, d, "no_action")
    assert bazaar.a.get(first).json()["orders"]["problems"] == 0


def test_the_key_that_does_not_work_is_no_new_one(bazaar: Bazaar) -> None:
    bought, _ = _released(bazaar, "key")
    body = {**WRONG, "problem_type": "key_does_not_work"}
    assert bought.buyer.post(f"{bought.mine}/problem", json=body).status_code == 200
    assert bazaar.a.post(f"{bought.shop}/problem/answer", json=PIECE).status_code == 200
    yes = {"yes": True, "offer_number": 1}
    assert bought.buyer.post(f"{bought.mine}/problem/answer", json=yes).status_code == 200
    same = {"digital_keys": {bought.item_id: "  OLD-KEY-1 "}}
    refused = bazaar.a.post(f"{bought.shop}/problem/done", json=same)
    assert (refused.status_code, error_code(refused)) == (409, "digital_key_same")
    assert bazaar.a.get(bought.shop).json()["problem"]["stage"] == "doing"


def test_a_shop_that_only_email_reaches_hears_what_staff_decided() -> None:
    for template in ("dispute.decided_for_seller", "order.refunded_for_seller"):
        assert template in order_email_texts.BY_EMAIL
        for lang in ("en", "am"):
            assert "MX-1" in order_email_texts.subject(template, "MX-1", lang)
