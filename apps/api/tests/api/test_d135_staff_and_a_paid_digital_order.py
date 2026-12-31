"""What MarkX staff do about a digital order that was said to be paid (D-135; the
gaps named in D-132, section 3), through the real API: they mark the report as
looked at, write to both sides, and end the order with a reason. Never a payment,
never the item, never money.

Every test here fails on the code before D-135: staff could only read.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.audit.models import AuditLog
from markx.core.brand import BRAND
from markx.notifications import texts
from markx.offers.models import InventoryReservation
from markx.ops import checks
from markx.orders.models import DigitalPayment, OrderItem, OrderStatusEvent, SellerOrder
from markx.payments.models import FeeCharge, LedgerEntry
from tests.api.test_d115_digital import KEY, Bought, _digital
from tests.api.test_d132_paying_for_a_digital_item import (
    NUMBER,
    _ask_for_help,
    _long_ago,
    _not_received,
    _say_paid,
    _told,
)
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import join_team, say_where_buyers_pay, staff_client

REASON = f"Nobody can show the payment, so {BRAND} ends this order."


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def reported(bazaar: Bazaar, db: DbSession) -> Bought:
    """A licence key, accepted, said to be paid; the shop is silent for a day, and
    the buyer asked MarkX for help."""
    say_where_buyers_pay(bazaar.a, bazaar.a_id, NUMBER)
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert _say_paid(bought).status_code == 200
    _long_ago(db, 25)
    assert _ask_for_help(bought).status_code == 200
    return bought


def _part_id(bought: Bought) -> str:
    return str(bought.part()["id"])


def _act(staff: ApiClient, bought: Bought, what: str, **body: Any) -> Any:
    return staff.post(f"/admin/orders/seller-orders/{_part_id(bought)}/{what}", json=body)


def _listed(staff: ApiClient) -> list[dict[str, Any]]:
    return [
        row
        for row in staff.get("/admin/orders/problems").json()
        if row["problem_type"] == "paid_not_released"
    ]


def _shop_sees(bought: Bought) -> dict[str, Any]:
    return dict(bought.bazaar.a.get(bought.shop).json())


def test_a_report_that_was_looked_at_says_so_and_comes_back_after_a_week(
    reported: Bought, db: DbSession
) -> None:
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    (before,) = _listed(support)
    assert before["looked_at"] is None
    db.rollback()
    late = datetime.now(UTC) + timedelta(hours=49)
    assert [f.key for f in checks.digital_payments_waiting(db, late)] == [
        "orders.digital_problem_overdue"
    ]
    assert _act(support, reported, "look-at-report").status_code == 200
    assert _act(support, reported, "look-at-report").status_code == 200  # once is enough
    (after,) = _listed(support)
    assert after["looked_at"] is not None
    assert after["decision_due_at"] > before["decision_due_at"]
    assert reported.part()["digital_payment"]["looked_at"] is not None
    db.rollback()
    assert checks.digital_payments_waiting(db, late) == []
    assert checks.digital_payments_waiting(db, late + timedelta(days=7)) != []
    assert db.scalar(
        select(func.count()).select_from(AuditLog).where(AuditLog.action == "order.look_at_report")
    ) == 1  # fmt: skip


def test_a_report_nobody_looked_at_comes_first_and_can_be_looked_at_again(
    reported: Bought, db: DbSession
) -> None:
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    assert _act(support, reported, "look-at-report").status_code == 200
    second = Bought(reported.bazaar, _digital(reported.bazaar, "key")["offer_id"])
    assert _say_paid(second).status_code == 200
    _long_ago(db, 25)
    assert _ask_for_help(second).status_code == 200
    order = [row["seller_order_id"] for row in _listed(support)]
    assert order == [_part_id(second), _part_id(reported)]
    # A week later it waits again, and is looked at again.
    db.rollback()
    week = timedelta(days=7, minutes=1)
    db.execute(
        update(DigitalPayment)
        .where(DigitalPayment.looked_at.is_not(None))
        .values(looked_at=DigitalPayment.looked_at - week)
    )
    db.commit()
    before = db.scalar(select(func.max(DigitalPayment.looked_at)))
    db.rollback()
    assert _act(support, reported, "look-at-report").status_code == 200
    after = db.scalar(select(func.max(DigitalPayment.looked_at)))
    assert before is not None
    assert after is not None
    assert after - before > timedelta(days=6)


def test_staff_write_to_both_sides_and_both_answer_in_the_order(
    reported: Bought, db: DbSession
) -> None:
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    early = reported.buyer.post(f"{reported.mine}/conversation", json={"body": "Hello?"})
    assert error_code(early) == "order_talk_not_begun"
    asked = _act(support, reported, "conversation", body="Which account did you pay to?")
    assert asked.status_code == 200, asked.text
    assert _told(reported.buyer, "order.talk") == 1
    assert _told(reported.bazaar.a, "order.talk_for_seller") == 1
    for client, path, words in (
        (reported.buyer, reported.mine, "The one on the page."),
        (reported.bazaar.a, reported.shop, "Nothing came."),
    ):
        assert client.post(f"{path}/conversation", json={"body": words}).status_code == 200
    said = [m["body"] for m in reported.part()["conversation"]["messages"]]
    assert said == ["Which account did you pay to?", "The one on the page.", "Nothing came."]
    shop = _shop_sees(reported)
    assert [m["body"] for m in shop["conversation"]["messages"]] == said
    # What the buyer wrote to MarkX alone stays there (D-132).
    assert shop["digital_payment"]["problem_text"] is None


def test_ended_with_a_reason_both_are_told_and_can_answer_and_nothing_moves(
    reported: Bought, db: DbSession
) -> None:
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    assert _act(support, reported, "end-reported", reason="No").status_code == 422
    ended = _act(support, reported, "end-reported", reason=REASON)
    assert ended.status_code == 200, ended.text
    part = reported.part()
    assert (part["status"], part["closed_reason"], part["paid_at"]) == (
        "cancelled", "ended_by_staff", None,
    )  # fmt: skip
    assert part["digital_payment"]["ended_by_staff"] is True
    assert KEY not in str(part)
    assert part["items"][0]["digital_released_at"] is None
    assert _told(reported.buyer, "order.ended_by_staff") == 1
    assert _told(reported.bazaar.a, "order.ended_by_staff_for_seller") == 1
    # No payment, no fee, no ledger; what was held is free again.
    db.rollback()
    for table in (FeeCharge, LedgerEntry):
        assert db.scalar(select(func.count()).select_from(table)) == 0
    assert db.scalar(select(func.count()).select_from(OrderItem).where(
        OrderItem.digital_key_encrypted.is_not(None))) == 0  # fmt: skip
    assert set(db.scalars(select(InventoryReservation.status))) <= {"released"}
    # Written down: who ended it, and why.
    logged = db.scalars(select(AuditLog).where(AuditLog.action == "order.end_reported")).one()
    assert (logged.after or {})["reason"] == REASON
    event = db.scalars(
        select(OrderStatusEvent).order_by(OrderStatusEvent.occurred_at.desc()).limit(1)
    ).one()
    assert (event.to_status, event.actor_type, event.actor_user_id) == (
        "cancelled", "staff", logged.actor_user_id,
    )  # fmt: skip
    # Both can answer the reason, for seven days.
    for client, path in ((reported.buyer, reported.mine), (reported.bazaar.a, reported.shop)):
        assert client.post(f"{path}/conversation", json={"body": "I see."}).status_code == 200
    said = [(m["author_type"], m["body"]) for m in _shop_sees(reported)["conversation"]["messages"]]
    assert said == [("staff", REASON), ("buyer", "I see."), ("seller", "I see.")]
    both = (reported.part, lambda: _shop_sees(reported))
    assert [see()["digital_payment"]["can_answer_staff"] for see in both] == [True, True]
    db.execute(
        update(DigitalPayment).values(ended_by_staff_at=datetime.now(UTC) - timedelta(days=8))
    )
    db.commit()
    late = reported.buyer.post(f"{reported.mine}/conversation", json={"body": "One more."})
    assert (late.status_code, error_code(late)) == (409, "order_talk_closed")
    assert len(reported.part()["conversation"]["messages"]) == 3  # still to be read
    # Then no page says any more that it can be answered (D-137).
    assert [see()["digital_payment"]["can_answer_staff"] for see in both] == [False, False]
    # It is over: not in the list, not to be paid, nothing to end twice.
    assert _listed(support) == []
    assert error_code(_act(support, reported, "end-reported", reason=REASON)) == (
        "order_not_awaiting_payment"
    )
    late_payment = reported.bazaar.a.post(
        f"{reported.shop}/payment", json={"method": "telebirr", "digital_keys": {}}
    )
    assert late_payment.status_code in (409, 422)


def test_the_reason_is_said_even_after_twenty_messages(reported: Bought, db: DbSession) -> None:
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    for number in range(20):
        assert _act(support, reported, "conversation", body=f"Message {number}").status_code == 200
    assert error_code(_act(support, reported, "conversation", body="More")) == "order_talk_full"
    assert _act(support, reported, "end-reported", reason=REASON).status_code == 200


def test_only_what_was_reported_and_only_by_staff_who_handle_cases_and_are_not_involved(
    bazaar: Bazaar, db: DbSession
) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, NUMBER)
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    acts: tuple[tuple[str, dict[str, Any]], ...] = (
        ("look-at-report", {}), ("end-reported", {"reason": REASON}),
    )  # fmt: skip
    for what, body in acts:
        assert error_code(_act(support, bought, what, **body)) == "payment_not_reported"
    assert error_code(_act(support, bought, "conversation", body="Hello")) == "order_talk_closed"
    _say_paid(bought)
    _not_received(bought)
    assert _ask_for_help(bought).status_code == 200
    finance = staff_client(db, "0911000301", StaffRole.FINANCE)
    themselves = ApiClient()
    themselves.sign_in("0911000302")
    join_team(bazaar.a, bazaar.a_id, themselves)
    insider = staff_client(db, "0911000302", StaffRole.SUPER_ADMIN)
    for what, body in (*acts, ("conversation", {"body": "Hello"})):
        assert _act(finance, bought, what, **body).status_code == 403
        refused = _act(insider, bought, what, **body)
        assert (refused.status_code, error_code(refused)) == (403, "conflict_of_interest"), what
        assert _act(bought.buyer, bought, what, **body).status_code == 403
    assert bought.part()["status"] == "confirmed"
    buyer_phone = bought.buyer.get("/me").json()["phone"].replace("+251", "0")
    own = staff_client(db, buyer_phone, StaffRole.SUPPORT)
    refused = _act(own, bought, "end-reported", reason=REASON)
    assert (refused.status_code, error_code(refused)) == (403, "conflict_own_order")


def test_the_shop_records_the_payment_at_the_moment_staff_end_it(
    reported: Bought, db: DbSession
) -> None:
    support = staff_client(db, "0911000300", StaffRole.SUPPORT)
    line = reported.part()["items"][0]["id"]
    start = threading.Barrier(2)
    answers: dict[str, int] = {}

    def run(name: str, act: Callable[[], Any]) -> None:
        start.wait()
        answers[name] = act().status_code

    part = _part_id(reported)
    both = [
        threading.Thread(target=run, args=one)
        for one in (
            ("end", lambda: support.post(
                f"/admin/orders/seller-orders/{part}/end-reported", json={"reason": REASON})),
            ("pay", lambda: reported.bazaar.a.post(
                f"{reported.shop}/payment", json={"method": "telebirr", "digital_keys": {line: KEY}})),
        )
    ]  # fmt: skip
    for one in both:
        one.start()
    for one in both:
        one.join(30)
    status = reported.part()["status"]
    assert sorted(answers.values()) == [200, 409], answers
    assert (status == "cancelled") == (answers["end"] == 200)
    db.rollback()
    order = db.scalars(select(SellerOrder)).one()
    assert (order.paid_at is None) == (status == "cancelled")


def test_the_messages_say_who_holds_the_money_in_both_languages() -> None:
    for template in ("order.ended_by_staff", "order.ended_by_staff_for_seller"):
        for language in ("en", "am"):
            said = texts.render_telegram(template, {"order_code": "MX-A3C4D6"}, language)
            assert "MX-A3C4D6" in said
            assert "7" in said
            assert ("money" if language == "en" else "ገንዘ") in said
