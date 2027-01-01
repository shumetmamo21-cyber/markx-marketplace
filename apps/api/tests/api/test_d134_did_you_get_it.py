""" "Did you get this order?" (D-134; the audit's M5): a sale that a shop marks
as failed or returned, or that nobody marks, is not lost from MarkX's bills.

Every test here fails on the code before D-134: the questions, the
conversation, the decision and the figures do not exist there.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import Engine, func, select, text
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.billing import service as billing
from markx.billing.models import SellerBill, SellerBillLine
from markx.notifications.models import Notification
from markx.ops import checks
from markx.orders import service
from markx.orders.models import SellerOrder
from markx.payments.models import CommissionRule, FeeCharge
from tests.api.test_d108_guest_checkout import _alpha_part, _guest_order, _split, _stored
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, join_team, make_listing, staff_client

FEE = 55_500  # 3% of 18,500 birr


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    made = Bazaar(db)
    db.add(CommissionRule(scope="default", payment_kind="direct", rate_bps=300, cap_santim=150_000))
    db.commit()
    return made


class Sent:
    """One phone from Alpha, on the road with its rider."""

    def __init__(
        self, bazaar: Bazaar, db: DbSession, *, buyer: tuple[ApiClient, str] | None = None
    ):
        self.bazaar, self.db = bazaar, db
        self.buyer, address = buyer or bazaar.buyer()
        add_to_cart(self.buyer, bazaar.a128["id"], 1)
        placed = checkout(self.buyer, address, {"alpha": "seller_rider"})
        assert placed.status_code == 201, placed.text
        self.order_id, self.code = placed.json()["id"], placed.json()["code"]
        self.part_id = placed.json()["seller_orders"][0]["id"]
        self.shop = f"/seller/{bazaar.a_id}/orders/{self.part_id}"
        self.mine = f"/me/orders/{self.order_id}/seller-orders/{self.part_id}"
        self.admin = f"/admin/orders/seller-orders/{self.part_id}"
        self.do("confirm", "ready", "dispatch")

    def do(self, *steps: str) -> None:
        for step in steps:
            body = {"reason": "Nobody opened the door"} if step in ("fail", "return") else {}
            path = {"fail": "delivery-failed", "return": "return"}.get(step, step)
            done = self.bazaar.a.post(f"{self.shop}/{path}", json=body)
            assert done.status_code == 200, f"{step}: {done.text}"

    def part(self) -> dict[str, Any]:
        return dict(
            self.buyer.get(f"/me/orders/{self.order_id}", params={"lang": "en"}).json()[
                "seller_orders"
            ][0]
        )

    def says(self, got_it: bool) -> Any:
        return self.buyer.post(f"{self.mine}/received", json={"got_it": got_it})

    def shop_sees(self) -> dict[str, Any]:
        return dict(self.bazaar.a.get(self.shop).json())

    def decide(self, staff: ApiClient, delivered: bool) -> Any:
        return staff.post(
            f"{self.admin}/decide-received",
            json={"delivered": delivered, "reason": "Both sides told us how it was."},
        )

    def fee(self) -> int | None:
        self.db.rollback()
        return self.db.scalar(
            select(FeeCharge.amount_santim).where(FeeCharge.seller_order_id == self.part_id)
        )


def _told(db: DbSession, prefix: str = "order.") -> list[str]:
    db.rollback()
    return list(
        db.scalars(
            select(Notification.template)
            .where(Notification.template.startswith(prefix))
            .order_by(Notification.created_at, Notification.id)
        )
    )


def _problems(staff: ApiClient) -> list[tuple[str, str]]:
    return [
        (row["problem_type"], row["order_code"])
        for row in staff.get("/admin/orders/problems").json()
    ]


# == asking and answering =========================================================================


def test_a_failed_or_returned_order_asks_its_buyer_and_yes_brings_it_to_staff(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    assert sent.part()["received"] is None
    assert error_code(sent.says(True)) == "received_question_closed"
    sent.do("fail")
    asked = sent.part()["received"]
    assert (asked["cause"], asked["can_answer"], asked["answer"]) == ("failed", True, None)
    until = datetime.fromisoformat(asked["answer_until"]) - datetime.now(UTC)
    assert timedelta(days=6, hours=23) < until <= timedelta(days=7)
    sent.do("return")
    assert sent.part()["received"]["cause"] == "returned"
    assert _problems(bazaar.staff) == []

    said = sent.says(True)
    assert said.status_code == 200, said.text
    assert said.json()["seller_orders"][0]["received"]["waits_for_staff"] is True
    assert _problems(bazaar.staff) == [("received_after_all", sent.code)]
    assert bazaar.staff.get("/admin/dashboard").json()["problems_open"] == 1
    # Staff read what both sides say; the shop hears of it at once, once.
    assert sent.says(True).status_code == 200
    assert _told(db).count("order.received_after_all_for_seller") == 1
    desk = bazaar.staff.get(f"/admin/orders/{sent.code}").json()["seller_orders"][0]
    assert (desk["status"], desk["closed_reason"], desk["received"]["answer"]) == (
        "returned", "Nobody opened the door", "yes",
    )  # fmt: skip
    assert sent.shop_sees()["received"]["answer"] == "yes"
    # Nothing is charged by the buyer's word.
    assert (sent.fee(), sent.shop_sees()["fee_status"]) == (None, "none")
    # The buyer may correct it, and it leaves the staff's list.
    assert sent.says(False).status_code == 200
    assert _problems(bazaar.staff) == []


def test_the_question_is_asked_once_for_each_attempt(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    assert sent.says(False).status_code == 200
    # Back to the shop after it: the same attempt, so the answer stands.
    sent.do("dispatch", "fail")
    again = sent.part()["received"]
    assert (again["answer"], again["can_answer"]) == (None, True)
    assert sent.says(False).status_code == 200
    sent.do("return")
    assert (sent.part()["received"]["answer"], sent.part()["received"]["cause"]) == ("no", "failed")
    db.rollback()
    count = db.scalar(text("select count(*) from received_questions"))
    assert count == 2


def test_what_is_brought_after_all_needs_no_answer_any_more(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    assert sent.says(True).status_code == 200
    sent.do("dispatch")
    # Sending it out again does not take a "yes" away from staff.
    assert _problems(bazaar.staff) == [("received_after_all", sent.code)]
    assert sent.part()["conversation"]["open"] is True
    code = sent.part()["handover_code"]
    assert bazaar.a.post(f"{sent.shop}/handover", json={"code": code}).status_code == 200
    assert sent.part()["received"] is None
    assert error_code(sent.says(True)) == "received_question_closed"
    refused = sent.decide(bazaar.staff, True)
    assert (refused.status_code, error_code(refused)) == (409, "received_not_waiting")


def test_an_order_that_ends_by_itself_asks_and_the_answer_is_open_for_seven_days(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], 1)
    placed = checkout(buyer, address, {"alpha": "seller_rider"}).json()
    part = placed["seller_orders"][0]["id"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm", json={}).status_code == 200
    later = datetime.now(UTC) + timedelta(days=15)
    assert service.cancel_overdue_fulfilment(db, now=later) == 1
    db.commit()
    asked = buyer.get(f"/me/orders/{placed['id']}").json()["seller_orders"][0]
    assert (asked["status"], asked["received"]["cause"]) == ("cancelled", "not_marked")
    path = f"/me/orders/{placed['id']}/seller-orders/{part}/received"

    def ended(days: float) -> None:
        when = datetime.now(UTC) - timedelta(days=days)
        db.execute(
            text("update received_questions set asked_at = :a, answer_until = :u"),
            {"a": when, "u": when + timedelta(days=7)},
        )
        db.commit()

    ended(7.01)
    refused = buyer.post(path, json={"got_it": True})
    assert (refused.status_code, error_code(refused)) == (409, "received_question_closed")
    shown = buyer.get(f"/me/orders/{placed['id']}").json()["seller_orders"][0]["received"]
    assert shown["can_answer"] is False
    ended(6.9)
    assert buyer.post(path, json={"got_it": True}).status_code == 200
    # A cancellation by the buyer asks nothing.
    other, address = bazaar.buyer()
    add_to_cart(other, bazaar.a128["id"], 1)
    placed = checkout(other, address, {"alpha": "seller_rider"}).json()
    mine = f"/me/orders/{placed['id']}/seller-orders/{placed['seller_orders'][0]['id']}"
    assert other.post(f"{mine}/cancel", json={}).status_code == 200
    assert other.get(f"/me/orders/{placed['id']}").json()["seller_orders"][0]["received"] is None


def test_a_digital_order_that_nobody_said_was_paid_asks_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    from tests.factories import new_idempotency_key, say_where_buyers_pay

    listing = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["phones"], digital_delivery="key", quantity=0,
        condition="new", delivers_by_seller_rider=False, offers_shop_collection=False,
    )  # fmt: skip
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, listing["offer_id"], 1)
    quote = buyer.post("/checkout/quote", json={"deliveries": []}).json()
    order = buyer.post(
        "/checkout",
        json={"deliveries": [], "payment_method": "telebirr",
              "expected_total_santim": quote["grand_total_santim"],
              "idempotency_key": new_idempotency_key()},
    ).json()  # fmt: skip
    part = order["seller_orders"][0]["id"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm", json={}).status_code == 200
    assert service.cancel_overdue_fulfilment(db, now=datetime.now(UTC) + timedelta(days=15)) == 1
    db.commit()
    # The founder's decision of 31 December 2026 (D-206): without "I have paid" nothing was handed over,
    # so nobody is asked, no answer is taken, and nothing is owed.
    now = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    assert (now["status"], now["received"]) == ("cancelled", None)
    said = buyer.post(
        f"/me/orders/{order['id']}/seller-orders/{part}/received", json={"got_it": True}
    )
    decided = bazaar.staff.post(
        f"/admin/orders/seller-orders/{part}/decide-received",
        json={"delivered": True, "reason": "The key was sent in a chat"},
    )
    assert (said.status_code, error_code(said)) == (409, "received_question_closed"), said.text
    assert (decided.status_code, error_code(decided)) == (409, "received_not_waiting"), decided.text
    db.rollback()
    assert db.scalar(select(func.count()).select_from(FeeCharge)) == 0


@pytest.mark.founders_new_account_days
def test_a_guest_answers_on_the_orders_own_link_and_a_buyers_link_does_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    _, order = _guest_order(bazaar)
    part = _alpha_part(db, _stored(db, order["order_code"]))
    shop = f"/seller/{bazaar.a_id}/orders/{part.id}"
    for step, body in (("confirm", {}), ("ready", {}), ("dispatch", {}),
                       ("delivery-failed", {"reason": "No answer"})):  # fmt: skip
        assert bazaar.a.post(f"{shop}/{step}", json=body).status_code == 200
    route, params = _split(order["tracking_path"])
    visitor = ApiClient(ip="203.0.113.77")
    seen = visitor.get(route, params=params).json()["seller_orders"]
    asked = next(p for p in seen if p["id"] == str(part.id))["received"]
    assert asked["can_answer"] is True
    answer = f"{route}/seller-orders/{part.id}/received"
    forged = visitor.post(answer, params={**params, "signature": "x" * 43}, json={"got_it": True})
    assert (forged.status_code, error_code(forged)) == (404, "tracking_link_invalid")
    said = visitor.post(answer, params=params, json={"got_it": True})
    assert said.status_code == 200, said.text
    assert _problems(bazaar.staff) == [("received_after_all", order["order_code"])]
    # Staff ask, and the guest answers there.
    admin = f"/admin/orders/seller-orders/{part.id}/conversation"
    talk = f"{route}/seller-orders/{part.id}/conversation"
    early = visitor.post(talk, params=params, json={"body": "Hello?"})
    assert (early.status_code, error_code(early)) == (409, "order_talk_not_begun")
    assert bazaar.staff.post(admin, json={"body": "When did it come?"}).status_code == 200
    answered = visitor.post(
        talk, params=params, json={"body": "On Monday, his brother brought it."}
    )
    assert answered.status_code == 200, answered.text
    messages = bazaar.a.get(shop).json()["conversation"]["messages"]
    assert [m["author_type"] for m in messages] == ["staff", "buyer"]

    # A signed-in buyer's link shows none of it and takes no answer.
    sent = Sent(bazaar, db)
    sent.do("fail")
    path = sent.buyer.get(f"/me/orders/{sent.order_id}").json()["tracking_path"]
    route, params = _split(path)
    shown = visitor.get(route, params=params).json()["seller_orders"][0]
    assert (shown["received"], shown["conversation"]) == (None, None)
    refused = visitor.post(
        f"{route}/seller-orders/{sent.part_id}/received", params=params, json={"got_it": True}
    )
    assert (refused.status_code, error_code(refused)) == (404, "order_not_found")


def test_nobody_answers_for_another_buyer(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    stranger, _ = bazaar.buyer()
    for path, body in (("received", {"got_it": True}), ("conversation", {"body": "Mine"})):
        refused = stranger.post(f"{sent.mine}/{path}", json=body)
        assert (refused.status_code, error_code(refused)) == (404, "order_not_found")
    assert bazaar.b.post(
        f"/seller/{bazaar.b_id}/orders/{sent.part_id}/conversation", json={"body": "Mine"}
    ).status_code == 404  # fmt: skip


# == staff write to both, and decide ==============================================================


def test_staff_write_to_both_and_both_can_answer_while_it_waits(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    assert error_code(
        bazaar.staff.post(f"{sent.admin}/conversation", json={"body": "Hello there"})
    ) == "order_talk_closed"  # fmt: skip
    sent.says(True)
    assert sent.part()["conversation"] == {"open": True, "messages": []}
    assert error_code(
        bazaar.a.post(f"{sent.shop}/conversation", json={"body": "It is not so"})
    ) == "order_talk_not_begun"  # fmt: skip
    question = {"body": "Who took the parcel?", "idempotency_key": "staff-asks-0000001"}
    for _ in range(2):  # sent again after a lost answer: there once
        assert bazaar.staff.post(f"{sent.admin}/conversation", json=question).status_code == 200
    assert sent.buyer.post(f"{sent.mine}/conversation", json={"body": "I did."}).status_code == 200
    assert bazaar.a.post(
        f"{sent.shop}/conversation", json={"body": "The rider brought it back."}
    ).status_code == 200  # fmt: skip
    said = [("staff", "Who took the parcel?"), ("buyer", "I did."),
            ("seller", "The rider brought it back.")]  # fmt: skip
    for view in (sent.part(), sent.shop_sees()):
        messages = view["conversation"]["messages"]
        assert [(m["author_type"], m["body"]) for m in messages] == said
        assert all(set(m) == {"author_type", "body", "created_at"} for m in messages)
    told = _told(db, "order.talk")
    assert (told.count("order.talk"), told.count("order.talk_for_seller")) == (2, 2)
    # Twenty each, and nothing more once it is decided; what was said stays.
    for i in range(19):
        assert (
            bazaar.a.post(f"{sent.shop}/conversation", json={"body": f"No {i}"}).status_code == 200
        )
    full = bazaar.a.post(f"{sent.shop}/conversation", json={"body": "And one more"})
    assert (full.status_code, error_code(full)) == (409, "order_talk_full")
    assert sent.decide(bazaar.staff, False).status_code == 200
    closed = sent.buyer.post(f"{sent.mine}/conversation", json={"body": "But I did!"})
    assert (closed.status_code, error_code(closed)) == (409, "order_talk_closed")
    assert sent.part()["conversation"]["open"] is False
    assert len(sent.part()["conversation"]["messages"]) == 22


def test_a_returned_order_decided_as_delivered_is_charged_beside_what_the_shop_said(
    bazaar: Bazaar, db: DbSession
) -> None:
    before = stock(db, bazaar.a128["id"])
    sent = Sent(bazaar, db)
    sent.do("fail", "return")
    sent.says(True)
    decided = sent.decide(bazaar.staff, True)
    assert decided.status_code == 200, decided.text
    desk = decided.json()["seller_orders"][0]
    assert (desk["status"], desk["closed_reason"]) == ("returned", "Nobody opened the door")
    assert (desk["received"]["decision"], desk["received"]["waits_for_staff"]) == (
        "delivered", False,
    )  # fmt: skip
    assert sent.fee() == FEE
    shop = sent.shop_sees()
    assert (shop["status"], shop["fee_status"], shop["fee_santim"]) == ("returned", "charged", FEE)
    assert shop["received"]["decision_reason"] == "Both sides told us how it was."
    # MarkX counts nobody's shelf: what the shop put back is the shop's to correct.
    assert stock(db, bazaar.a128["id"]) == before
    assert_stock_is_consistent(db)
    assert _told(db, "order.decided") == [
        "order.decided_delivered",
        "order.decided_delivered_for_seller",
    ]
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []
    # Once.
    again = sent.decide(bazaar.staff, True)
    assert (again.status_code, error_code(again)) == (409, "received_not_waiting")
    db.rollback()
    line = db.scalars(select(AuditLog).where(AuditLog.action == "order.decide_received")).one()
    assert (line.before["status"], line.after["decision"], line.after["fee_santim"]) == (
        "returned", "delivered", FEE,
    )  # fmt: skip


def test_an_order_whose_delivery_just_failed_is_completed_on_the_usual_way(
    bazaar: Bazaar, db: DbSession
) -> None:
    on_hand, _ = stock(db, bazaar.a128["id"])
    sent = Sent(bazaar, db)
    sent.do("fail")
    sent.says(True)
    assert sent.decide(bazaar.staff, True).status_code == 200
    part = sent.part()
    assert part["status"] == "delivered"
    assert [e["to_status"] for e in part["events"]][-3:] == [
        "delivery_failed", "out_for_delivery", "delivered",
    ]  # fmt: skip
    assert {e["actor_type"] for e in part["events"][-2:]} == {"staff"}
    assert part["received"]["decision"] == "delivered"
    # The buyer has the usual time to report a problem; then it completes, and is
    # charged like every sale.
    assert (part["can_report_problem"], sent.fee()) == (True, None)
    shop = sent.shop_sees()
    assert (shop["fee_status"], shop["fee_santim"]) == ("estimate", None)
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []
    assert service.complete_after_problem_window(db, now=datetime.now(UTC)) == 0
    assert service.complete_after_problem_window(db, now=datetime.now(UTC) + timedelta(days=8)) == 1
    db.commit()
    assert sent.part()["status"] == "completed"
    assert sent.fee() == FEE
    assert stock(db, bazaar.a128["id"]) == (on_hand - 1, 0)
    assert_stock_is_consistent(db)
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []


def test_after_the_decision_the_buyer_can_still_report_a_problem(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    sent.says(True)
    assert sent.decide(bazaar.staff, True).status_code == 200
    told = sent.buyer.post(
        f"{sent.mine}/problem", json={"problem_type": "damaged", "description": "It is broken"}
    )
    assert told.status_code == 200, told.text
    settled = bazaar.staff.post(
        f"{sent.admin}/resolve-problem",
        json={"decision": "seller_refunded", "reason": "Broken when it came",
              "goods_returned": True},
    )  # fmt: skip
    assert settled.status_code == 200, settled.text
    assert (sent.part()["status"], sent.fee()) == ("refunded", None)
    assert (sent.shop_sees()["fee_status"], sent.shop_sees()["fee_santim"]) == ("none", None)
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []
    # It was delivered, and still there was no sale.
    figures = bazaar.staff.get("/admin/orders/without-sale").json()["all_shops"]
    assert (figures["accepted"], figures["without_sale"]) == (1, 1)


def test_a_parcel_nobody_speaks_of_is_asked_about_once_and_can_be_decided(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)

    def ask(hours: float) -> int:
        db.rollback()
        count = service.ask_about_the_road(db, now=datetime.now(UTC) + timedelta(hours=hours))
        db.commit()
        return count

    assert ask(47) == 0
    assert (ask(49), ask(50), ask(500)) == (1, 0, 0)
    assert _told(db, "order.did_you_get_it") == ["order.did_you_get_it"]
    asked = sent.part()["received"]
    assert (asked["cause"], asked["can_answer"]) == ("on_the_road", True)
    assert sent.part()["status"] == "out_for_delivery"
    assert sent.says(True).status_code == 200
    assert _problems(bazaar.staff) == [("received_after_all", sent.code)]
    assert sent.decide(bazaar.staff, True).status_code == 200
    assert [e["to_status"] for e in sent.part()["events"]][-2:] == ["out_for_delivery", "delivered"]
    # Decided as not delivered, it stays where it is, and is asked about again
    # only when it goes out once more.
    other = Sent(bazaar, db)
    assert ask(49) == 1
    other.says(True)
    assert other.decide(bazaar.staff, False).status_code == 200
    assert other.part()["status"] == "out_for_delivery"
    assert ask(500) == 0
    db.execute(text("update received_questions set asked_at = now()"))  # it was asked later
    db.commit()
    other.do("fail", "dispatch")
    assert ask(500) == 1
    assert other.part()["received"]["answer"] is None


def test_a_no_on_the_road_does_not_answer_for_what_the_shop_says_later(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    assert service.ask_about_the_road(db, now=datetime.now(UTC) + timedelta(hours=49)) == 1
    db.execute(text("update received_questions set asked_at = now()"))
    db.commit()
    assert sent.says(False).status_code == 200  # not yet
    sent.do("fail")
    asked = sent.part()["received"]
    assert (asked["cause"], asked["answer"], asked["can_answer"]) == ("failed", None, True)
    assert sent.says(True).status_code == 200
    assert _problems(bazaar.staff) == [("received_after_all", sent.code)]


def test_an_undecided_yes_is_not_asked_again_and_a_return_gives_the_whole_time(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent, silent = Sent(bazaar, db), Sent(bazaar, db)
    sent.do("fail")
    sent.says(True)
    sent.do("dispatch", "fail", "return")
    db.rollback()
    assert db.scalar(text("select count(*) from received_questions")) == 1
    assert sent.part()["received"]["answer"] == "yes"
    assert _problems(bazaar.staff) == [("received_after_all", sent.code)]
    # Whoever has not answered is told again when it goes back, and has 7 days.
    silent.do("fail")
    db.execute(
        text("update received_questions set answer_until = answer_until - interval '6 days' "
             "where seller_order_id = :p"), {"p": silent.part_id},
    )  # fmt: skip
    db.commit()
    before = datetime.fromisoformat(silent.part()["received"]["answer_until"])
    silent.do("return")
    after = datetime.fromisoformat(silent.part()["received"]["answer_until"])
    assert after - before > timedelta(days=5, hours=23)


def test_the_shop_hears_of_a_yes_once_however_often_it_is_corrected(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    for got_it in (True, False, True, False, True):
        assert sent.says(got_it).status_code == 200
    assert _told(db).count("order.received_after_all_for_seller") == 1


def test_an_answer_during_a_decision_waits_for_it(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail", "return")
    sent.says(True)
    db.rollback()
    db.execute(
        text("select id from seller_orders where id = :p for no key update"), {"p": sent.part_id}
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        waiting = pool.submit(sent.says, False)
        with pytest.raises(TimeoutError):
            waiting.result(timeout=1)
        db.rollback()
        assert waiting.result(timeout=20).status_code == 200


def test_the_part_belongs_to_the_order_that_is_named(bazaar: Bazaar, db: DbSession) -> None:
    one, two = Sent(bazaar, db), Sent(bazaar, db)
    two.do("fail")
    for path, body in (("received", {"got_it": True}), ("conversation", {"body": "Hello"})):
        refused = one.buyer.post(
            f"/me/orders/{one.order_id}/seller-orders/{two.part_id}/{path}", json=body
        )
        assert (refused.status_code, error_code(refused)) == (404, "order_not_found")


@pytest.mark.founders_new_account_days
def test_answers_and_messages_have_an_hourly_limit(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from markx.orders import aftercare, router

    monkeypatch.setattr(router, "ORDER_WORDS_PER_HOUR", 2)
    monkeypatch.setattr(aftercare, "GUEST_ACTS_PER_HOUR", 2)
    sent = Sent(bazaar, db)
    sent.do("fail")
    assert [sent.says(True).status_code for _ in range(3)] == [200, 200, 429]
    assert bazaar.staff.post(
        f"{sent.admin}/conversation", json={"body": "Who took it?"}
    ).status_code == 200  # fmt: skip
    assert sent.buyer.post(f"{sent.mine}/conversation", json={"body": "I did"}).status_code == 429
    codes = [
        bazaar.a.post(f"{sent.shop}/conversation", json={"body": f"No {i}"}).status_code
        for i in range(3)
    ]
    assert codes == [200, 200, 429]
    _, order = _guest_order(bazaar)
    part = _alpha_part(db, _stored(db, order["order_code"]))
    route, params = _split(order["tracking_path"])
    path = f"{route}/seller-orders/{part.id}/received"
    codes = [ApiClient().post(path, params=params, json={"got_it": True}).status_code
             for _ in range(3)]  # fmt: skip
    assert codes == [409, 409, 429]


def test_a_message_key_counts_for_its_author_and_what_staff_write_is_logged(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    sent.says(True)
    same = {"body": "The same key", "idempotency_key": "everybody-uses-this-1"}
    for client, path in (
        (bazaar.staff, sent.admin),
        (sent.buyer, sent.mine),
        (bazaar.a, sent.shop),
    ):
        assert client.post(f"{path}/conversation", json=same).status_code == 200
    assert [m["author_type"] for m in sent.part()["conversation"]["messages"]] == [
        "staff", "buyer", "seller",
    ]  # fmt: skip
    db.rollback()
    lines = db.scalars(select(AuditLog).where(AuditLog.action == "order.write_to_both")).all()
    assert [(line.target_id, line.after) for line in lines] == [(sent.part_id, None)]


def test_decided_as_not_delivered_charges_nothing(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail", "return")
    sent.says(True)
    assert sent.decide(bazaar.staff, False).status_code == 200
    assert (sent.fee(), sent.shop_sees()["fee_status"]) == (None, "none")
    assert _problems(bazaar.staff) == []
    assert error_code(sent.says(True)) == "received_question_closed"
    assert _told(db, "order.decided") == [
        "order.decided_not_delivered", "order.decided_not_delivered_for_seller",
    ]  # fmt: skip


def test_two_staff_deciding_at_once_charge_one_fee(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail", "return")
    sent.says(True)
    staff = [bazaar.staff, staff_client(db, "0911000311", StaffRole.SUPPORT)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(r.status_code for r in pool.map(lambda s: sent.decide(s, True), staff))
    assert codes == [200, 409]
    db.rollback()
    assert db.scalar(select(func.count()).select_from(FeeCharge)) == 1


def test_who_may_write_and_decide(bazaar: Bazaar, db: DbSession) -> None:
    """Not finance or catalogue, not a member of the shop, not the buyer (D-098)."""
    insider, shopper = (staff_client(db, f"091100030{i}") for i in (1, 3))
    member = ApiClient()
    member.sign_in("0911000301")
    join_team(bazaar.a, bazaar.a_id, member)
    sent = Sent(bazaar, db, buyer=bazaar.buyer("0911000303"))
    sent.do("fail")
    sent.says(True)
    for staff, code in ((insider, "conflict_of_interest"), (shopper, "conflict_own_order")):
        for refused in (
            sent.decide(staff, True),
            staff.post(f"{sent.admin}/conversation", json={"body": "Hello there"}),
        ):
            assert (refused.status_code, error_code(refused)) == (403, code)
    for number, role in (("0911000304", StaffRole.FINANCE), ("0911000305", StaffRole.CATALOGUE)):
        assert sent.decide(staff_client(db, number, role), True).status_code == 403
    assert sent.decide(staff_client(db, "0911000306", StaffRole.SUPPORT), True).status_code == 200


# == the bill, the figures, the watch =============================================================


def test_the_fee_is_on_the_months_bill_and_can_be_taken_back(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail", "return")
    sent.says(True)
    assert sent.decide(bazaar.staff, True).status_code == 200
    today = datetime.now(UTC).date()
    days = {"first_day": str(today - timedelta(days=1)), "last_day": str(today + timedelta(days=1))}
    export = bazaar.staff.get("/admin/exports/fees", params=days).text
    assert (sent.code in export, "555.00" in export) == (True, True)
    assert bazaar.staff.get("/admin/dashboard").json()["fees_santim"] == FEE
    # The shop's own start page says what the bill will.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/summary").json()["fees"]["month_santim"] == FEE

    month = billing.month_of(datetime.now(UTC))
    after = billing.month_bounds(month)[1] + timedelta(hours=1)
    # Not on the bill of the month before.
    assert billing.prepare_monthly_bills(db, billing.month_bounds(month)[0]) == 0
    assert billing.prepare_monthly_bills(db, after) == 1
    db.commit()
    bill = db.scalars(select(SellerBill)).one()
    assert (bill.total_santim, bill.sales_santim) == (FEE, 1_850_000)
    line = db.scalars(select(SellerBillLine)).one()
    assert (str(line.seller_order_id), line.kind) == (sent.part_id, "fee")
    # The next month does not bill it again.
    later = billing.month_bounds(billing.next_month(month))[1] + timedelta(hours=1)
    assert billing.prepare_monthly_bills(db, later) == 0
    back = bazaar.staff.post(
        f"/admin/seller-orders/{sent.part_id}/fee-reversal",
        json={"reason": "returned", "note": "We were wrong about this one."},
    )
    assert back.status_code == 200, back.text
    assert sent.shop_sees()["fee_status"] == "reversed"
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []


def test_staff_see_for_each_shop_what_ended_without_a_sale_beside_all_shops(
    bazaar: Bazaar, db: DbSession
) -> None:
    returned, decided, running = (Sent(bazaar, db) for _ in range(3))
    for sent in (returned, decided):
        sent.do("fail", "return")
    decided.says(True)
    assert decided.decide(bazaar.staff, True).status_code == 200
    # Beta accepted one that nobody marked, and declined one, which is not accepted.
    beta = []
    for _ in range(2):
        buyer, address = bazaar.buyer()
        add_to_cart(buyer, bazaar.b128["id"], 1)
        placed = checkout(buyer, address, {"beta": "shop_collection"}).json()
        beta.append(f"/seller/{bazaar.b_id}/orders/{placed['seller_orders'][0]['id']}")
    assert bazaar.b.post(f"{beta[0]}/confirm", json={}).status_code == 200
    assert bazaar.b.post(f"{beta[1]}/decline", json={"reason": "Sold out"}).status_code == 200
    # Only Beta's hold runs out: its part is not on the road.
    assert service.cancel_overdue_fulfilment(db, now=datetime.now(UTC) + timedelta(days=15)) == 1
    db.commit()
    figures = bazaar.staff.get("/admin/orders/without-sale").json()
    assert figures["days"] == 30
    assert figures["all_shops"] == {
        "accepted": 4, "without_sale": 2, "returned": 1, "not_marked": 1, "share": 0.5,
    }  # fmt: skip
    rows = {row.pop("trade_name"): row for row in figures["shops"]}
    assert rows["Alpha"] == {
        "seller_id": bazaar.a_id, "accepted": 3, "without_sale": 1, "returned": 1,
        "not_marked": 0, "share": 0.3333,
    }  # fmt: skip
    assert (rows["Beta"]["accepted"], rows["Beta"]["not_marked"]) == (1, 1)
    assert running.part()["status"] == "out_for_delivery"
    # Older than 30 days: out of the figures.
    db.execute(
        text("update seller_orders set confirmed_at = confirmed_at - interval '31 days' "
             "where seller_id = :s"), {"s": bazaar.b_id},
    )  # fmt: skip
    db.commit()
    assert bazaar.staff.get("/admin/orders/without-sale").json()["all_shops"]["accepted"] == 3
    finance = staff_client(db, "0911000304", StaffRole.FINANCE)
    assert finance.get("/admin/orders/without-sale").status_code == 403


def test_the_reconciliation_finds_a_fee_without_a_sale_and_a_sale_without_a_fee(
    bazaar: Bazaar, db: DbSession, migrator_engine: Engine
) -> None:
    charged, uncharged = Sent(bazaar, db), Sent(bazaar, db)
    for sent in (charged, uncharged):
        sent.do("fail", "return")
        sent.says(True)
        assert sent.decide(bazaar.staff, True).status_code == 200
    assert checks.fees_and_ledger(db, datetime.now(UTC)) == []
    # As no code can do it: one decision gone, one fee gone.
    db.rollback()
    with migrator_engine.begin() as owner:
        owner.execute(
            text("update received_questions set decision = null, decided_at = null, "
                 "decided_by_user_id = null, decision_reason = null where seller_order_id = :p"),
            {"p": charged.part_id},
        )  # fmt: skip
        owner.execute(text("alter table fee_charges disable trigger user"))
        owner.execute(
            text("delete from fee_charges where seller_order_id = :p"), {"p": uncharged.part_id}
        )
        owner.execute(text("alter table fee_charges enable trigger user"))
    (finding,) = checks.fees_and_ledger(db, datetime.now(UTC))
    assert "1 fee charge(s) are on a part that was not sold" in finding.summary
    assert "1 part(s) decided as delivered have no fee charge" in finding.summary
    db.rollback()


def test_the_watch_tells_staff_of_one_that_waits_too_long(bazaar: Bazaar, db: DbSession) -> None:
    sent = Sent(bazaar, db)
    sent.do("fail")
    # Counted from the answer, not from the question.
    db.execute(text("update received_questions set asked_at = asked_at - interval '3 days'"))
    db.commit()
    sent.says(True)
    db.rollback()
    assert checks.received_waiting(db, datetime.now(UTC) + timedelta(hours=47)) == []
    (finding,) = checks.received_waiting(db, datetime.now(UTC) + timedelta(hours=49))
    assert sent.code in finding.summary
    assert db.scalar(select(func.count()).select_from(SellerOrder)) == 1
