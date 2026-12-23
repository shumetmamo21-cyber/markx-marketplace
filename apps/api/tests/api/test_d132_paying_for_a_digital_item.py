"""The buyer of a digital product is not left alone (D-132), through the real
API: where to pay, "I have paid", the shop's two answers, asking MarkX for
help, and that none of it releases the item.

Every test here fails on the code before D-132: nothing said where to pay, and
"I have paid" did not exist.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole, User
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.core.security import decrypt_text
from markx.notifications import texts
from markx.notifications.models import Notification
from markx.ops import checks
from markx.orders import paying, service
from markx.orders.models import DigitalPayment, OrderStatusEvent, PaymentClaim, SellerOrder
from markx.sellers.models import BuyerPaymentAccount, SellerMember, SellerRole
from markx.telegram_bot import keyboards
from markx.telegram_bot.texts import error_text
from markx.worker.outbox import drain
from tests.api.test_d115_digital import KEY, Bought, _digital, _place
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, say_where_buyers_pay, staff_client
from tests.standins.smtp import SmtpStandIn

NUMBER = "0911000999"
REFERENCE = "TESTONLY01"
WHERE = "buyer-payment-account"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def bought(bazaar: Bazaar) -> Bought:
    """A licence key ordered, and accepted by a shop that says where to pay."""
    say_where_buyers_pay(bazaar.a, bazaar.a_id, NUMBER)
    return Bought(bazaar, _digital(bazaar, "key")["offer_id"])


def _say_paid(bought: Bought, reference: str = REFERENCE, method: str = "telebirr") -> Any:
    return bought.buyer.post(
        f"{bought.mine}/paid",
        params={"lang": "en"},
        json={"method": method, "reference": reference},
    )


def _read_by_the_shop(bought: Bought) -> list[dict[str, Any]]:
    return list(bought.bazaar.a.get(bought.shop).json()["digital_payment"]["claims"])


def _not_received(bought: Bought, claim_id: str | None = None) -> Any:
    """The shop answers the claim it has read: the last one, unless told."""
    if claim_id is None:
        read = _read_by_the_shop(bought)
        claim_id = read[-1]["id"] if read else str(uuid.uuid4())
    return bought.bazaar.a.post(
        f"{bought.shop}/payment-not-received", params={"lang": "en"}, json={"claim_id": claim_id}
    )


def _ask_for_help(bought: Bought, words: str = "I paid and got no key.") -> Any:
    return bought.buyer.post(f"{bought.mine}/payment-problem", json={"description": words})


def _status(bought: Bought) -> str:
    return str(bought.part()["status"])


def _payment(bought: Bought) -> dict[str, Any]:
    return dict(bought.part()["digital_payment"])


def _told(client: ApiClient, template: str) -> int:
    return [n["template"] for n in client.get("/me/notifications").json()].count(template)


def _long_ago(db: DbSession, hours: float) -> None:
    """The buyer said it so many hours earlier than they did."""
    db.execute(
        update(PaymentClaim).values(claimed_at=PaymentClaim.claimed_at - timedelta(hours=hours))
    )
    db.commit()


# -- where buyers pay -----------------------------------------------------------------------


def test_only_the_owner_reads_and_writes_where_buyers_pay_and_is_told_of_every_change(
    bazaar: Bazaar, db: DbSession
) -> None:
    path = f"/seller/{bazaar.a_id}/{WHERE}"
    assert bazaar.a.get(path).json() is None
    saved = say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911 000 999", account_name=" Abebe  K. ")
    assert (saved["kind"], saved["account_number"], saved["account_name"], saved["bank_name"]) == (
        "telebirr", "+251911000999", "Abebe K.", None,
    )  # fmt: skip
    assert bazaar.a.get(path).json() == saved
    assert _told(bazaar.a, "seller.payment_details_changed") == 1  # the first one too

    # Another shop's owner, a buyer, and the shop's own members who are not
    # its owner: none may see or change it.
    member, _ = bazaar.buyer()
    user_id = member.get("/me").json()["id"]
    for role in (SellerRole.MANAGER, SellerRole.FINANCE):
        db.execute(text("delete from seller_members where user_id = :u"), {"u": user_id})
        db.add(SellerMember(seller_id=bazaar.a_id, user_id=user_id, role=role.value))
        db.commit()
        for refused in (
            member.get(path),
            member.put(
                path, json={"kind": "telebirr", "account_name": "X Y", "account_number": NUMBER}
            ),
        ):
            assert refused.status_code == 403, (role, refused.text)
    assert bazaar.b.get(path).status_code in (403, 404)

    # The same again is no change, and nobody is told.
    say_where_buyers_pay(bazaar.a, bazaar.a_id, NUMBER, account_name="Abebe K.")
    assert _told(bazaar.a, "seller.payment_details_changed") == 1
    say_where_buyers_pay(
        bazaar.a, bazaar.a_id, "1000-2000-3000", kind="bank", bank_name="Test Bank"
    )
    assert _told(bazaar.a, "seller.payment_details_changed") == 2
    # The old details stay in the records, marked replaced, and encrypted.
    rows = db.scalars(select(BuyerPaymentAccount).order_by(BuyerPaymentAccount.created_at)).all()
    assert [(row.status, row.kind, row.account_last4) for row in rows] == [
        ("replaced", "telebirr", "0999"), ("active", "bank", "3000"),
    ]  # fmt: skip
    assert b"100020003000" not in rows[1].account_number_encrypted
    assert decrypt_text(rows[1].account_number_encrypted) == "100020003000"
    trail = db.scalars(
        select(AuditLog).where(AuditLog.action == "seller_buyer_payment_account.set")
    ).all()
    assert len(trail) == 2
    assert "100020003000" not in str([(row.before, row.after) for row in trail])


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"account_number": "0111234567"}, "telebirr_number_invalid"),
        ({"kind": "bank", "bank_name": "Test Bank", "account_number": "12AB5678"}, "account_number_invalid"),
        ({"kind": "bank", "account_number": "1000200030"}, "payment_name_invalid"),
        ({"account_name": "A"}, "payment_name_invalid"),
        ({"account_name": "Abebe\nKebede"}, "payment_name_invalid"),
        ({"account_name": "Abebe\u202e Kebede"}, "payment_name_invalid"),
        # Letters that show nothing, that look like others, or that are a number.
        ({"account_name": "\u3164\u3164"}, "payment_name_invalid"),
        ({"account_name": "Abebe\ufe0f K."}, "payment_name_invalid"),
        ({"account_name": "\u0410bebe Kebede"}, "payment_name_invalid"),
        ({"account_name": "Call 0911 234 567"}, "payment_name_invalid"),
        ({"account_name": "Abebe (0911)/234,567"}, "payment_name_invalid"),
    ],
)  # fmt: skip
def test_what_a_buyer_could_not_pay_to_is_refused(
    bazaar: Bazaar, body: dict[str, Any], code: str
) -> None:
    whole = {"kind": "telebirr", "account_name": "Abebe K.", "account_number": NUMBER, **body}
    refused = bazaar.a.put(f"/seller/{bazaar.a_id}/{WHERE}", json=whole)
    assert (refused.status_code, error_code(refused)) == (422, code)
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/{WHERE}").json() is None


def test_no_digital_order_is_accepted_before_the_owner_wrote_where_buyers_pay(
    bazaar: Bazaar,
) -> None:
    listing = _digital(bazaar, "key")
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, listing["offer_id"])
    placed = _place(buyer)
    assert placed.status_code == 201, placed.text
    (part,) = placed.json()["seller_orders"]
    shop = f"/seller/{bazaar.a_id}/orders/{part['id']}"
    assert bazaar.a.get(shop).json()["where_to_pay_missing"] is True
    refused = bazaar.a.post(f"{shop}/confirm", json={})
    assert (refused.status_code, error_code(refused)) == (409, "where_to_pay_missing")
    # The bot's "Accept" says so in its own words.
    for language in ("en", "am"):
        assert "MX-TEST" in error_text("where_to_pay_missing", language, "MX-TEST")
    # Nothing moved: it still waits, and may still be declined or accepted.
    assert bazaar.a.get(shop).json()["status"] == "placed"
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    assert bazaar.a.get(shop).json()["where_to_pay_missing"] is False
    assert bazaar.a.post(f"{shop}/confirm", json={}).status_code == 200


def test_a_buyer_sees_where_to_pay_only_on_their_own_order_and_only_once_it_is_accepted(
    bazaar: Bazaar, db: DbSession
) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, NUMBER)
    listing = _digital(bazaar, "key")
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, listing["offer_id"])
    order = _place(buyer).json()
    (part,) = order["seller_orders"]
    assert part["digital_payment"] is None
    # Neither before ordering nor before the shop's answer.
    before = buyer.get(f"/catalog/products/{listing['slug']}/offers").text
    before += buyer.get(f"/me/orders/{order['id']}").text
    assert "911000999" not in before
    assert "Abebe Electronics" not in str(part["digital_payment"])

    shop = f"/seller/{bazaar.a_id}/orders/{part['id']}"
    accepted = bazaar.a.post(f"{shop}/confirm", json={})
    assert accepted.status_code == 200, accepted.text
    mine = buyer.get(f"/me/orders/{order['id']}").json()
    assert mine["seller_orders"][0]["digital_payment"]["pay_to"] == {
        "kind": "telebirr", "bank_name": None, "account_name": "Abebe Electronics",
        "account_number": "+251911000999", "account_last4": "0999",
    }  # fmt: skip
    # Not in the list of orders, not on the link that opens without signing
    # in, not to somebody else; the shop's page and staff's: four digits.
    assert "911000999" not in buyer.get("/me/orders").text
    link = mine["tracking_path"].removeprefix("/api/v1")
    tracked = ApiClient().get(link)
    assert tracked.status_code == 200, tracked.text
    assert tracked.json()["seller_orders"][0]["digital_payment"] is None
    assert "911000999" not in tracked.text
    other, _ = bazaar.buyer()
    assert other.get(f"/me/orders/{order['id']}").status_code == 404
    for page in (
        bazaar.a.get(shop).json()["digital_payment"],
        bazaar.staff.get(f"/admin/orders/{order['code']}").json()["seller_orders"][0]["digital_payment"],
    ):  # fmt: skip
        assert (page["pay_to"]["account_number"], page["pay_to"]["account_last4"]) == (None, "0999")
    # Nor does any message carry it.
    told = db.scalars(select(Notification)).all()
    assert "911000999" not in str([(row.template, row.params) for row in told])


def test_an_order_keeps_where_its_buyer_was_told_to_pay(bazaar: Bazaar, bought: Bought) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911000888", account_name="Another Name")
    assert _payment(bought)["pay_to"]["account_number"] == "+251911000999"
    assert _payment(bought)["pay_to"]["account_name"] == "Abebe Electronics"
    later = Bought(bazaar, _digital(bazaar, "key", title_en="Another key")["offer_id"])
    assert _payment(later)["pay_to"]["account_number"] == "+251911000888"


# -- "I have paid" --------------------------------------------------------------------------


def test_i_have_paid_tells_the_shop_at_once_and_releases_nothing(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    said = _say_paid(bought, " test only 01 ")
    assert said.status_code == 200, said.text
    (part,) = said.json()["seller_orders"]
    (claim,) = part["digital_payment"]["claims"]
    assert (claim["method"], claim["reference"], claim["answer"]) == ("telebirr", REFERENCE, None)
    # Only said: no payment is recorded, nothing is released or moved.
    assert (part["status"], part["paid_at"], part["paid_method"]) == ("confirmed", None, None)
    assert bought.item()["digital_key"] is None
    assert bought.item()["digital_released_at"] is None
    assert bought.link().status_code == 404
    assert db.scalar(select(func.count()).select_from(OrderStatusEvent)) == 2  # placed, confirmed
    # The shop is told, and reads it on its page.
    assert _told(bazaar.a, "order.digital_paid_for_seller") == 1
    shown = bazaar.a.get(bought.shop).json()["digital_payment"]
    assert (shown["claims"][0]["reference"], shown["can_answer"]) == (REFERENCE, True)
    # The same again (its answer was lost) is said once.
    assert _say_paid(bought).status_code == 200
    assert len(_payment(bought)["claims"]) == 1
    assert _told(bazaar.a, "order.digital_paid_for_seller") == 1
    # The shop records the payment as always, and only that releases it.
    assert bought.pay(digital_keys={bought.item_id: KEY}).status_code == 200
    assert bought.item()["digital_key"] == KEY
    late = _say_paid(bought, "TESTONLY02")
    assert (late.status_code, error_code(late)) == (409, "order_not_awaiting_payment")


def test_only_the_buyer_of_an_accepted_digital_order_can_say_it(
    bazaar: Bazaar, bought: Bought
) -> None:
    other, _ = bazaar.buyer()
    body = {"method": "telebirr", "reference": REFERENCE}
    assert other.post(f"{bought.mine}/paid", json=body).status_code == 404
    assert ApiClient().post(f"{bought.mine}/paid", json=body).status_code == 401
    assert bazaar.a.post(f"{bought.mine}/paid", json=body).status_code == 404
    for wrong, code in (
        ({**body, "method": "cash"}, "invalid_request"),
        ({**body, "reference": "see http://x.example"}, "payment_reference_invalid"),
        ({**body, "reference": "AB1"}, "payment_reference_invalid"),
        ({**body, "reference": "ከፍያለሁ አመሰግናለሁ"}, "payment_reference_invalid"),
    ):
        refused = bought.buyer.post(f"{bought.mine}/paid", json=wrong)
        assert refused.status_code == 422, refused.text
        assert error_code(refused) == code or code == "invalid_request"
    assert _payment(bought)["claims"] == []


def test_goods_that_are_carried_are_paid_at_the_handover_and_know_no_i_have_paid(
    bazaar: Bazaar,
) -> None:
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    order = checkout(buyer, address_id, {"alpha": "seller_rider"}).json()
    (part,) = order["seller_orders"]
    path = f"/me/orders/{order['id']}/seller-orders/{part['id']}"
    refused = buyer.post(f"{path}/paid", json={"method": "telebirr", "reference": REFERENCE})
    assert (refused.status_code, error_code(refused)) == (409, "order_not_digital")
    assert part["digital_payment"] is None


def test_the_shop_answers_that_it_received_nothing_and_the_buyer_corrects_or_cancels(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    early = _not_received(bought)
    assert (early.status_code, error_code(early)) == (409, "nothing_to_answer")
    assert _say_paid(bought).status_code == 200
    answered = _not_received(bought)
    assert answered.status_code == 200, answered.text
    assert answered.json()["digital_payment"]["can_answer"] is False
    assert _told(bought.buyer, "order.digital_not_received") == 1
    assert db.scalar(
        select(func.count()).where(AuditLog.action == "seller_order.payment_not_received")
    ) == 1  # fmt: skip
    seen = _payment(bought)
    assert (seen["claims"][0]["answer"], seen["can_claim"]) == ("not_received", True)
    # Said again (the answer was lost), it is said and told once.
    assert _not_received(bought).status_code == 200
    assert _told(bought.buyer, "order.digital_not_received") == 1
    # The buyer corrects it: the shop is told again, the first stays written.
    assert _say_paid(bought, "TESTONLY02", "bank_transfer").status_code == 200
    assert _told(bazaar.a, "order.digital_paid_for_seller") == 2
    assert [(c["reference"], c["answer"]) for c in _payment(bought)["claims"]] == [
        (REFERENCE, "not_received"), ("TESTONLY02", None),
    ]  # fmt: skip
    # Or cancels, as before.
    cancelled = bought.buyer.post(f"{bought.mine}/cancel", json={})
    assert cancelled.status_code == 200, cancelled.text
    assert bought.part()["status"] == "cancelled"
    assert error_code(_say_paid(bought, "TESTONLY03")) == "order_not_awaiting_payment"


def test_a_member_without_the_orders_role_cannot_answer_for_the_shop(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    assert _say_paid(bought).status_code == 200
    body = {"claim_id": _read_by_the_shop(bought)[0]["id"]}
    assert bazaar.b.post(
        f"/seller/{bazaar.b_id}/orders/{bought.part_id}/payment-not-received", json=body
    ).status_code == 404  # fmt: skip
    for path in ("payment-not-received", "end-unpaid"):
        refused = bought.buyer.post(f"{bought.shop}/{path}", json=body)
        assert refused.status_code in (403, 404)
    # A member of this very shop who does not handle its orders.
    clerk, _ = bazaar.buyer()
    db.add(
        SellerMember(
            seller_id=bazaar.a_id, user_id=clerk.get("/me").json()["id"], role=SellerRole.CATALOGUE
        )
    )
    db.commit()
    for path in ("payment-not-received", "end-unpaid"):
        assert clerk.post(f"{bought.shop}/{path}", json=body).status_code == 403
    assert _payment(bought)["claims"][0]["answer"] is None


def test_it_is_said_five_times_for_one_order_and_ten_times_an_hour(
    bazaar: Bazaar, bought: Bought
) -> None:
    for number in range(paying.CLAIMS_PER_ORDER):
        assert _say_paid(bought, f"TESTONLY0{number}").status_code == 200
    assert _payment(bought)["can_claim"] is False
    more = _say_paid(bought, "TESTONLY99")
    assert (more.status_code, error_code(more)) == (409, "payment_claims_used_up")
    for _ in range(4):
        _say_paid(bought, "TESTONLY99")
    stopped = _say_paid(bought, "TESTONLY99")
    assert (stopped.status_code, error_code(stopped)) == (429, "rate_limited")
    # The shop can still release it, and is not flooded.
    assert _told(bazaar.a, "order.digital_paid_for_seller") == paying.CLAIMS_PER_ORDER
    assert bought.pay(digital_keys={bought.item_id: KEY}).status_code == 200


# -- never cancelled by itself --------------------------------------------------------------


def test_an_order_said_to_be_paid_is_never_cancelled_by_itself(
    bought: Bought, db: DbSession
) -> None:
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    later = datetime.now(UTC) + timedelta(days=60)
    assert service.cancel_overdue_fulfilment(db, now=later) == 0
    db.commit()
    assert bought.part()["status"] == "confirmed"
    # It is not forgotten either: the operations watch names the order.
    (finding,) = checks.digital_payments_waiting(db, later)
    assert finding.key == "orders.digital_paid_waiting"
    assert finding.details["order_codes"] == [bought.order["code"]]
    assert checks.digital_payments_waiting(db, datetime.now(UTC)) == []


def test_i_have_paid_said_while_the_job_runs_keeps_the_order(
    bought: Bought, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The job has chosen the order and the buyer's word arrives just before
    it takes the row: it is asked again once the row is held."""
    said: list[bool] = []

    def nobody_yet() -> Any:
        if not said:
            said.append(True)
            assert _say_paid(bought).status_code == 200
        return SellerOrder.id == uuid.UUID(int=0)  # nobody: as when the job looked

    monkeypatch.setattr(paying, "claimed", nobody_yet)
    later = datetime.now(UTC) + timedelta(days=60)
    assert service.cancel_overdue_fulfilment(db, now=later) == 0
    db.commit()
    assert said
    assert bought.part()["status"] == "confirmed"


# -- asking MarkX for help ------------------------------------------------------------------


def test_a_silent_shop_can_be_reported_after_a_day_and_staff_see_the_order(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    support = staff_client(db, "0911000201", StaffRole.SUPPORT)
    # Not before anything was said, and not before the shop had its day.
    assert error_code(_ask_for_help(bought)) == "payment_problem_too_early"
    assert _say_paid(bought).status_code == 200
    _long_ago(db, 23.9)
    assert _payment(bought)["can_report_problem"] is False
    early = _ask_for_help(bought)
    assert (early.status_code, error_code(early)) == (409, "payment_problem_too_early")
    # A correction does not start the day again.
    assert _say_paid(bought, "TESTONLY02").status_code == 200
    _long_ago(db, 0.2)
    assert _payment(bought)["can_report_problem"] is True
    nothing_yet = support.get("/admin/orders/problems")
    assert nothing_yet.json() == [], nothing_yet.text
    reported = _ask_for_help(bought)
    assert reported.status_code == 200, reported.text
    seen = _payment(bought)
    assert seen["problem_text"] == "I paid and got no key."
    assert seen["can_report_problem"] is False
    # The buyer, the shop and staff know.
    assert _told(bought.buyer, "order.problem_reported") == 1
    assert _told(bazaar.a, "order.digital_problem_for_seller") == 1
    (row,) = support.get("/admin/orders/problems").json()
    assert (row["order_code"], row["problem_type"], row["status"]) == (
        bought.order["code"], "paid_not_released", "open",
    )  # fmt: skip
    due = datetime.fromisoformat(row["decision_due_at"]) - datetime.fromisoformat(row["opened_at"])
    assert due == timedelta(hours=48)
    page = bazaar.staff.get(f"/admin/orders/{bought.order['code']}").json()["seller_orders"][0]
    assert [c["reference"] for c in page["digital_payment"]["claims"]] == [REFERENCE, "TESTONLY02"]
    assert page["digital_payment"]["problem_text"] == "I paid and got no key."
    # The same report again is one report; other words are not taken twice.
    assert _ask_for_help(bought).status_code == 200
    assert _told(bazaar.a, "order.digital_problem_for_seller") == 1
    assert error_code(_ask_for_help(bought, "And again.")) == "payment_problem_reported"
    # Late: the operations watch says so.
    found = checks.digital_payments_waiting(db, datetime.now(UTC) + timedelta(hours=49))
    assert [finding.key for finding in found] == ["orders.digital_problem_overdue"]
    # Nothing was released by asking; once the shop records it, all is well
    # and the order leaves the staff's list.
    assert bought.item()["digital_key"] is None
    assert bought.pay(digital_keys={bought.item_id: KEY}).status_code == 200
    assert support.get("/admin/orders/problems").json() == []


def test_a_shop_that_received_nothing_can_be_reported_at_once(bought: Bought) -> None:
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    assert _payment(bought)["can_report_problem"] is True
    assert _ask_for_help(bought).status_code == 200


def test_an_order_waiting_for_staff_does_not_use_up_the_buyers_open_orders(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    buyer = db.scalar(
        select(User)
        .join(Notification, Notification.user_id == User.id)
        .where(Notification.template == "order.digital_confirmed")
    )
    assert buyer is not None
    assert service.open_order_count(db, buyer.id) == 1
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    assert service.open_order_count(db, buyer.id) == 1
    assert _ask_for_help(bought).status_code == 200
    db.rollback()
    assert service.open_order_count(db, buyer.id) == 0


def test_an_order_accepted_before_all_this_can_still_be_said_to_be_paid(
    bought: Bought, db: DbSession
) -> None:
    """The shop's own way of telling the buyer where to pay stays; the rest
    helps those orders too."""
    db.execute(text("delete from digital_payments"))
    db.commit()
    seen = _payment(bought)
    assert (seen["pay_to"], seen["can_claim"], seen["claims"]) == (None, True, [])
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    assert _ask_for_help(bought).status_code == 200
    kept = db.scalars(select(DigitalPayment)).one()
    assert kept.account_id is None


# -- words and records ----------------------------------------------------------------------


def test_every_new_message_says_what_to_do_in_both_languages() -> None:
    for template in (
        "order.digital_not_received", "order.digital_paid_for_seller",
        "order.digital_problem_for_seller", "seller.payment_details_changed",
    ):  # fmt: skip
        for language in ("en", "am"):
            words = texts.render_telegram(template, {"order_code": "MX-A3C4D6"}, language)
            assert words is not None
            assert words != texts.GENERIC_TEXT[language], (template, language)
            assert template.startswith("seller.") or "MX-A3C4D6" in words
    seller_id = str(uuid.uuid4())
    buttons = keyboards.for_notification(
        "seller.payment_details_changed", {"seller_id": seller_id}, "en"
    )
    assert f"/en/seller/{seller_id}/buyers-pay" in str(buttons)


def test_the_read_only_role_cannot_read_where_buyers_pay_or_what_they_said(db: DbSession) -> None:
    for table in ("seller_buyer_payment_accounts", "digital_payments", "payment_claims"):
        assert (
            db.scalar(text(f"select has_table_privilege('markx_readonly', '{table}', 'select')"))
            is False
        )


# -- what the independent review asked for --------------------------------------------------


def test_the_shop_answers_only_the_claim_it_has_read(bazaar: Bazaar, bought: Bought) -> None:
    """The shop's page still shows the first reference while the buyer corrects
    it: the answer to the first is no answer to the second."""
    assert _say_paid(bought, "WRONG001").status_code == 200
    read = _read_by_the_shop(bought)[0]["id"]
    assert _say_paid(bought, "RIGHT002").status_code == 200
    refused = _not_received(bought, read)
    assert (refused.status_code, error_code(refused)) == (409, "payment_claim_changed")
    assert [c["answer"] for c in _payment(bought)["claims"]] == [None, None]
    assert _told(bought.buyer, "order.digital_not_received") == 0
    assert _not_received(bought).status_code == 200
    assert [c["answer"] for c in _payment(bought)["claims"]] == [None, "not_received"]


def test_what_the_buyer_writes_to_markx_never_reaches_the_shop(
    bazaar: Bazaar, bought: Bought
) -> None:
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    assert _ask_for_help(bought, "Please call me, but not the shop.").status_code == 200
    for page in (bought.shop, f"/seller/{bazaar.a_id}/orders"):
        shown = bazaar.a.get(page)
        assert shown.status_code == 200
        assert "but not the shop" not in shown.text
    assert bazaar.a.get(bought.shop).json()["digital_payment"]["problem_reported_at"] is not None
    assert _payment(bought)["problem_text"] == "Please call me, but not the shop."


def test_a_shop_may_end_an_order_the_buyer_did_not_come_back_to(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    """Or one false "I have paid" would keep the order open, and the shop from
    closing, for ever. Never by itself, and not before a week."""

    def end() -> Any:
        return bazaar.a.post(f"{bought.shop}/end-unpaid")

    assert error_code(end()) == "order_not_yet_endable"
    assert _say_paid(bought).status_code == 200
    assert error_code(end()) == "order_not_yet_endable"  # it has not answered yet
    assert _not_received(bought).status_code == 200
    early = end()
    assert (early.status_code, error_code(early)) == (409, "order_not_yet_endable")
    shown = bazaar.a.get(bought.shop).json()["digital_payment"]
    assert (shown["can_end"], shown["end_opens_at"] is not None) == (False, True)
    db.execute(
        update(PaymentClaim).values(answered_at=PaymentClaim.answered_at - timedelta(days=7))
    )
    db.commit()
    assert bazaar.a.get(bought.shop).json()["digital_payment"]["can_end"] is True
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/close").status_code == 409
    ended = end()
    assert ended.status_code == 200, ended.text
    part = bought.part()
    assert (part["status"], part["closed_reason"]) == ("cancelled", "payment_not_received")
    assert _told(bought.buyer, "order.digital_ended_unpaid") == 1
    assert part["digital_payment"]["pay_to"]["account_number"] is None  # nobody pays any more
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/close").status_code == 200


def test_a_shop_cannot_end_an_order_the_buyer_answered_or_asked_markx_about(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    assert _say_paid(bought, "TESTONLY02").status_code == 200
    db.execute(
        update(PaymentClaim)
        .where(PaymentClaim.answered_at.is_not(None))
        .values(answered_at=PaymentClaim.answered_at - timedelta(days=30))
    )
    db.commit()
    assert error_code(bazaar.a.post(f"{bought.shop}/end-unpaid")) == "order_not_yet_endable"
    assert _not_received(bought).status_code == 200
    assert _ask_for_help(bought).status_code == 200
    db.execute(
        update(PaymentClaim).values(answered_at=PaymentClaim.answered_at - timedelta(days=30))
    )
    db.commit()
    refused = bazaar.a.post(f"{bought.shop}/end-unpaid")
    assert (refused.status_code, error_code(refused)) == (409, "payment_problem_with_markx")
    assert _status(bought) == "confirmed"
    # Not for ever: after a month, in which staff could look, the shop may; or
    # a false report would keep the order open, and the shop from closing.
    assert _payment(bought)["end_opens_at"] is not None  # the buyer reads from when
    db.execute(
        update(DigitalPayment).values(
            problem_reported_at=DigitalPayment.problem_reported_at - timedelta(days=30)
        )
    )
    db.commit()
    assert bazaar.a.post(f"{bought.shop}/end-unpaid").status_code == 200
    assert _status(bought) == "cancelled"


def test_only_one_reported_order_is_left_out_of_the_buyers_open_orders(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    """Saying "paid" and asking for help again and again opens no more orders."""
    settings_store.set_setting(db, "risk.new_account_max_open_orders", 5)
    db.commit()
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    assert _ask_for_help(bought).status_code == 200
    second = Bought.__new__(Bought)
    second.bazaar, second.buyer = bazaar, bought.buyer
    add_to_cart(second.buyer, _digital(bazaar, "key", title_en="A second key")["offer_id"])
    placed = _place(second.buyer)
    assert placed.status_code == 201, placed.text
    second.order_id = placed.json()["id"]
    second.part_id = placed.json()["seller_orders"][0]["id"]
    second.shop = f"/seller/{bazaar.a_id}/orders/{second.part_id}"
    second.mine = f"/me/orders/{second.order_id}/seller-orders/{second.part_id}"
    assert bazaar.a.post(f"{second.shop}/confirm", json={}).status_code == 200
    assert _say_paid(second, "TESTONLY09").status_code == 200
    assert _not_received(second).status_code == 200
    assert _ask_for_help(second).status_code == 200
    buyer_id = uuid.UUID(second.buyer.get("/me").json()["id"])
    db.rollback()
    assert service.open_order_count(db, buyer_id) == 1


def test_a_buyer_is_held_back_from_a_place_that_was_changed_and_from_a_suspended_shop(
    bazaar: Bazaar, bought: Bought
) -> None:
    assert _payment(bought)["hold_back"] is None
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911000777")
    seen = _payment(bought)
    # What the buyer was told stays, with the advice to ask the shop first.
    assert (seen["hold_back"], seen["pay_to"]["account_number"]) == (
        "changed_since", "+251911000999",
    )  # fmt: skip
    suspended = bazaar.staff.post(
        f"/admin/sellers/{bazaar.a_id}/suspend", json={"reason": "Under review"}
    )
    assert suspended.status_code == 200, suspended.text
    seen = _payment(bought)
    assert (seen["hold_back"], seen["pay_to"]["account_number"]) == ("shop_suspended", None)
    assert _say_paid(bought).status_code == 200  # whoever paid before can still say so


def test_changing_where_buyers_pay_is_told_by_email_and_limited(
    email_on: SmtpStandIn, bazaar: Bazaar, db: DbSession
) -> None:
    owner_id = bazaar.a.get("/me").json()["id"]
    db.execute(
        update(User).where(User.id == owner_id).values(
            email="shop@example.com", email_confirmed_at=datetime.now(UTC),
            password_hash="x", password_changed_at=datetime.now(UTC),
        )
    )  # fmt: skip
    db.commit()
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    drain(limit=None)
    [told] = email_on.taken
    assert told.recipient == "shop@example.com"
    assert "Where your buyers pay you was changed" in str(told.message["Subject"])
    assert "0911000999" not in told.part("plain").replace(" ", "")
    for number in range(9):
        say_where_buyers_pay(bazaar.a, bazaar.a_id, f"091100010{number}")
    stopped = bazaar.a.put(
        f"/seller/{bazaar.a_id}/{WHERE}",
        json={"kind": "telebirr", "account_name": "Abebe K.", "account_number": NUMBER},
    )
    assert (stopped.status_code, error_code(stopped)) == (429, "rate_limited")


def test_everything_at_once_ends_in_one_valid_state(
    bazaar: Bazaar, bought: Bought, db: DbSession
) -> None:
    """The buyer corrects, cancels and asks for help, the shop answers and
    records the payment, and the nightly job runs, all at the same moment."""
    assert _say_paid(bought).status_code == 200
    _long_ago(db, 24 * 30)
    claim_id = _read_by_the_shop(bought)[0]["id"]

    def job() -> int:
        from markx.core.db import session_scope

        with session_scope() as session:
            service.cancel_overdue_fulfilment(session, now=datetime.now(UTC) + timedelta(days=60))
        return 200

    tasks: list[Callable[[], int]] = [
        lambda: _say_paid(bought, "TESTONLY07").status_code,
        lambda: _not_received(bought, claim_id).status_code,
        lambda: _ask_for_help(bought).status_code,
        lambda: bought.buyer.post(f"{bought.mine}/cancel", json={}).status_code,
        lambda: bought.pay(digital_keys={bought.item_id: KEY}).status_code,
        job,
    ]
    barrier = threading.Barrier(len(tasks))

    def run(task: Callable[[], int]) -> int:
        barrier.wait(timeout=30)
        return task()

    with ThreadPoolExecutor(len(tasks)) as pool:
        answers = list(pool.map(run, tasks))
    assert set(answers) <= {200, 409}, answers
    part = bought.part()
    released = bought.item()["digital_key"] is not None
    assert (part["status"], part["paid_at"] is not None, released) in (
        ("delivered", True, True), ("cancelled", False, False),
    )  # fmt: skip


def test_the_dashboard_counts_it_and_only_waiting_digital_orders_miss_the_place_to_pay(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    carried = checkout(buyer, address_id, {"alpha": "seller_rider"}).json()["seller_orders"][0][
        "id"
    ]
    # Goods that are carried need no place to pay.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{carried}").json()[
        "where_to_pay_missing"
    ] is False  # fmt: skip
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    before = bazaar.staff.get("/admin/dashboard").json()["problems_open"]
    assert _say_paid(bought).status_code == 200
    assert _not_received(bought).status_code == 200
    assert _ask_for_help(bought).status_code == 200
    assert bazaar.staff.get("/admin/dashboard").json()["problems_open"] == before + 1
