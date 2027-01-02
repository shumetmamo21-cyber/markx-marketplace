"""D-183: nobody gets stuck at the door, or at the second order.

A buyer who cannot show the code confirms by phone, and MarkX's staff write down whom they reached:
the order then counts as handed over exactly as with the code. And an order takes one of a new
buyer's places only until it is handed over; a refusal says what is true for this person. Every test
here fails on the code before D-183.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffMember, StaffRole, User
from markx.audit.models import AuditLog
from markx.core import ethiopian, settings_store
from markx.kept.texts import TEMPLATES as KEPT
from markx.notifications.models import Notification
from markx.notifications.order_email_texts import SUBJECTS
from markx.notifications.texts import render_telegram
from markx.orders import limits, service
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import OrderStatusEvent, PhoneConfirmation, SellerOrder
from markx.payments.models import CommissionRule
from tests.api.test_d108_guest_checkout import _guest_order, _place, _track, _visitor
from tests.api.test_d119_email_sign_in import _registered
from tests.api.test_d134_did_you_get_it import Sent
from tests.api.test_d180_all_of_ethiopia import place_it
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import (
    STAFF_PASSWORD,
    add_to_cart,
    add_to_team_by_number,
    address_body,
    new_idempotency_key,
    staff_client,
)

REACHED = {"reached": "Abebe Kebede", "phone": "0911 22 33 44", "password": STAFF_PASSWORD}


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    made = Bazaar(db)
    db.add(CommissionRule(scope="default", payment_kind="direct", rate_bps=300, cap_santim=150_000))
    db.commit()
    return made


def confirms(staff: ApiClient, part_id: str, **more: Any) -> Any:
    return staff.post(
        f"/admin/orders/seller-orders/{part_id}/confirm-by-phone", json=REACHED | more
    )


# -- the buyer who cannot show the code ------------------------------------------------------------


@pytest.mark.parametrize("where", ["out_for_delivery", "delivery_failed"])
def test_a_call_to_the_buyer_ends_the_order_exactly_as_the_code_does(
    bazaar: Bazaar, db: DbSession, where: str
) -> None:
    sent = Sent(bazaar, db)
    if where == "delivery_failed":
        sent.do("fail")
    page = bazaar.staff.get(f"/admin/orders/{sent.code}").json()["seller_orders"][0]
    assert page["by_phone"] == {
        "possible": True, "reached": None, "phone": None, "confirmed_at": None,
    }  # fmt: skip
    before = datetime.now(UTC)
    done = confirms(bazaar.staff, sent.part_id)
    assert done.status_code == 200, done.text
    part = done.json()["seller_orders"][0]
    assert part["status"] == "delivered"
    assert (part["by_phone"]["reached"], part["by_phone"]["phone"]) == ("Abebe Kebede", "0911 22 33 44")  # fmt: skip
    # The buyer has the usual 72 hours, and nobody but staff reads whom they reached.
    mine = sent.part()
    until = datetime.fromisoformat(mine["problem_window_ends_at"]) - before
    assert timedelta(hours=72) <= until < timedelta(hours=72, minutes=1)
    assert (mine["can_report_problem"], mine["can_confirm_received"]) == (True, True)
    assert (mine["by_phone"], mine["handover_code"]) == (None, None)
    assert "Kebede" not in sent.bazaar.a.get(sent.shop).text
    # It stands in the history, for both sides.
    assert [event["reason"] for event in mine["events"]][-1] == "confirmed_by_phone"
    shop = sent.shop_sees()
    assert [event["reason"] for event in shop["events"]][-1] == "confirmed_by_phone"
    # The shop writes down the payment, and the 3% follows when the time is over.
    paid = bazaar.a.post(f"{sent.shop}/payment", json={"method": "cash"})
    assert paid.status_code == 200, paid.text
    assert sent.fee() is None
    service.complete_after_problem_window(db, now=before + timedelta(hours=73))
    db.commit()
    assert sent.fee() == 55_500
    assert stock(db, bazaar.a128["id"]) == (4, 0)
    assert_stock_is_consistent(db)


def test_both_sides_are_told_in_every_way_and_the_log_keeps_no_number(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    assert confirms(bazaar.staff, sent.part_id).status_code == 200
    told = {
        row.template: row.params
        for row in db.scalars(
            select(Notification).where(Notification.template.startswith("order.confirmed_by_phone"))
        )
    }
    assert set(told) == {"order.confirmed_by_phone", "order.confirmed_by_phone_for_seller"}
    for template, params in told.items():
        assert template in SUBJECTS
        for language in ("en", "am"):
            text = render_telegram(template, params, language)
            assert sent.code in text
            assert "Abebe" not in text
    assert "order.confirmed_by_phone" in KEPT  # and a guest who keeps the order
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "order.confirm_by_phone")).one()
    assert entry.before == {"status": "out_for_delivery"}
    assert entry.after == {"number": "another", "ends_in": "3344"}
    kept = db.get_one(PhoneConfirmation, sent.part_id)
    assert (kept.reached, kept.phone, kept.status_before) == ("Abebe Kebede", "0911 22 33 44", "out_for_delivery")  # fmt: skip
    # Pressed once more after an answer that was lost, it changes nothing.
    assert confirms(bazaar.staff, sent.part_id, reached="Somebody else").status_code == 200
    db.expire_all()
    assert db.get_one(PhoneConfirmation, sent.part_id).reached == "Abebe Kebede"
    events = select(func.count()).select_from(OrderStatusEvent)
    delivered = events.where(
        OrderStatusEvent.seller_order_id == sent.part_id, OrderStatusEvent.to_status == "delivered"
    )
    assert db.scalar(delivered) == 1


def test_only_goods_that_can_be_handed_over_are_confirmed_by_phone(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    order = place_it(buyer, address_id, {"alpha": "seller_rider"}).json()
    part = order["seller_orders"][0]["id"]
    path = f"/seller/{bazaar.a_id}/orders/{part}"

    def refused() -> None:
        answer = confirms(bazaar.staff, part)
        assert (answer.status_code, error_code(answer)) == (409, "order_not_to_be_confirmed_by_phone")  # fmt: skip

    refused()  # the shop has not answered
    for step in ("confirm", "ready"):
        bazaar.a.post(f"{path}/{step}")
        refused()  # accepted; packed, and not with its rider yet
    bazaar.a.post(f"{path}/dispatch", json={})
    assert confirms(bazaar.staff, part).status_code == 200
    # What waits at the shop for its buyer.
    other, address_id = bazaar.buyer()
    add_to_cart(other, bazaar.a128["id"])
    fetched = place_it(other, address_id, {"alpha": "shop_collection"}).json()
    part = fetched["seller_orders"][0]["id"]
    path = f"/seller/{bazaar.a_id}/orders/{part}"
    bazaar.a.post(f"{path}/confirm")
    refused()
    bazaar.a.post(f"{path}/ready")
    assert confirms(bazaar.staff, part).status_code == 200
    row = db.get_one(SellerOrder, part)
    assert row.status == "delivered"


def test_a_wrong_password_and_whoever_belongs_to_the_shop_change_nothing(
    bazaar: Bazaar, db: DbSession
) -> None:
    sent = Sent(bazaar, db)
    wrong = confirms(bazaar.staff, sent.part_id, password="not it at all")
    assert (wrong.status_code, error_code(wrong)) == (403, "staff_password_wrong")
    db.rollback()
    member = db.scalars(select(StaffMember)).first()
    assert member is not None
    assert member.failed_logins == 1  # it counts like a wrong sign-in to the staff area
    for body in ({"phone": "ask her"}, {"reached": " "}, {"password": ""}):
        assert confirms(bazaar.staff, sent.part_id, **body).status_code == 422
    # Somebody whose role handles no orders, and somebody of this shop.
    finance = staff_client(db, "0911000209", StaffRole.FINANCE)
    assert confirms(finance, sent.part_id).status_code == 403
    seen = finance.get(f"/admin/orders/{sent.code}").json()["seller_orders"][0]
    assert seen["by_phone"] is None
    support = staff_client(db, "0911000208", StaffRole.SUPPORT)
    add_to_team_by_number(db, bazaar.a_id, "0911000208")
    own = confirms(support, sent.part_id)
    assert own.status_code in (403, 409), own.text
    assert error_code(own).startswith("conflict_")
    assert sent.part()["status"] == "out_for_delivery"
    assert db.scalar(select(func.count()).select_from(PhoneConfirmation)) == 0


def test_the_same_for_an_order_without_an_account(bazaar: Bazaar, db: DbSession) -> None:
    _, placed = _guest_order(bazaar)
    link = placed["tracking_path"]
    part = _track(link)["seller_orders"][0]["id"]
    path = f"/seller/{bazaar.a_id}/orders/{part}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{path}/{step}", json={}).status_code == 200
    done = confirms(bazaar.staff, part, phone="0911777001")
    assert done.status_code == 200, done.text
    entry = db.scalars(select(AuditLog).where(AuditLog.action == "order.confirm_by_phone")).one()
    assert entry.after is not None
    assert entry.after["number"] == "first"  # the order's own number
    seen = _track(link)["seller_orders"][0]
    assert (seen["status"], seen["can_report_problem"], seen["by_phone"]) == ("delivered", True, None)  # fmt: skip


# -- the second order ----------------------------------------------------------------------------------


def with_email(bazaar: Bazaar, name: str = "abebe", ip: str = "203.0.113.41") -> tuple[ApiClient, str]:  # fmt: skip
    """Somebody who signs in with email and password: no phone number is confirmed."""
    client = _registered(f"{name}@example.com", ip)
    made = client.post("/me/addresses", json=address_body(bazaar.area_id))
    assert made.status_code == 201, made.text
    return client, str(made.json()["id"])


def orders(bazaar: Bazaar, who: tuple[ApiClient, str], lang: str = "en") -> Any:
    client, address_id = who
    add_to_cart(client, bazaar.a128["id"])
    read = client.post(
        "/checkout/quote",
        json={
            "address_id": address_id,
            "deliveries": [{"store_slug": "alpha", "method": "seller_rider"}],
        },
    ).json()
    return client.post(
        "/checkout", params={"lang": lang},
        json={
            "address_id": address_id,
            "deliveries": [{"store_slug": "alpha", "method": "seller_rider"}],
            "payment_method": "cash", "expected_total_santim": read["grand_total_santim"],
            "idempotency_key": new_idempotency_key(),
        },
    )  # fmt: skip


def handed_over(bazaar: Bazaar, client: ApiClient, order: dict[str, Any]) -> None:
    part = order["seller_orders"][0]["id"]
    path = f"/seller/{bazaar.a_id}/orders/{part}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{path}/{step}", json={}).status_code == 200
    code = client.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]["handover_code"]
    done = bazaar.a.post(f"{path}/handover", json={"code": code})
    assert done.status_code == 200, done.text


def older(db: DbSession, client: ApiClient, days: int) -> None:
    who = client.get("/me").json()["id"]
    db.execute(
        update(User).where(User.id == who).values(created_at=func.now() - timedelta(days=days))
    )
    db.commit()


@pytest.mark.founders_new_account_days
def test_from_the_first_order_with_an_email_address_to_the_fourth(
    bazaar: Bazaar, db: DbSession
) -> None:
    who = with_email(bazaar)
    client, _ = who
    first = orders(bazaar, who)
    assert first.status_code == 201, first.text
    # The second one: which order is open, what ends it, and the way there.
    refused = orders(bazaar, who)
    assert (refused.status_code, error_code(refused)) == (409, "new_buyer_too_many_open_orders")
    said = refused.json()["error"]["details"]
    code = first.json()["code"]
    ends = (datetime.now(UTC) + timedelta(days=30)).astimezone(ADDIS_ABABA).date()
    day = ethiopian.day_in_words(ends, "en")
    assert said["words"] == [
        f"Order {code} is still open.",
        "You can have one open order at a time.",
        "As soon as it is handed over to you, you can order again.",
        "You can also cancel it on its page.",
        f"From {day} on these limits are higher for you, once an order has been handed over to "
        # Telegram is not prepared here, so nothing is said of it; where it is, the way to confirm the number
        # comes with its button (D-215, `test_d215_before_anything_is_typed.py`).
        "you.",
    ]
    assert (said["link"], said["link_words"]) == (f"/orders/{first.json()['id']}", f"Open order {code}")  # fmt: skip
    amharic = orders(bazaar, who, "am").json()["error"]["details"]["words"]
    assert len(amharic) == 5
    assert code in amharic[0]
    # Handed over, and not completed yet: now the second one goes.
    handed_over(bazaar, client, first.json())
    second = orders(bazaar, who)
    assert second.status_code == 201, second.text
    third = orders(bazaar, who)
    assert error_code(third) == "new_buyer_too_many_open_orders"
    # One was handed over: only the days are left.
    assert third.json()["error"]["details"]["words"][-1] == f"From {day} on these limits are higher for you."  # fmt: skip
    # After thirty days it has the limits of an account with a confirmed number: three at a time.
    older(db, client, 31)
    third, fourth = orders(bazaar, who), orders(bazaar, who)
    assert (third.status_code, fourth.status_code) == (201, 201), fourth.text
    fifth = orders(bazaar, who)
    assert (fifth.status_code, error_code(fifth)) == (409, "too_many_open_orders")
    said = fifth.json()["error"]["details"]
    assert said["words"] == [
        f"Orders {second.json()['code']}, {third.json()['code']}, {fourth.json()['code']} are still open.",
        "You can have at most 3 open orders at a time.",
        "As soon as one of them is handed over to you, you can order again.",
    ]
    assert said["link"] == f"/orders/{second.json()['id']}"


@pytest.mark.founders_new_account_days
def test_time_alone_or_an_order_with_an_open_problem_does_not_end_the_limits(
    bazaar: Bazaar, db: DbSession
) -> None:
    who = with_email(bazaar)
    client, _ = who
    older(db, client, 400)
    first = orders(bazaar, who)
    refused = orders(bazaar, who)
    assert error_code(refused) == "new_buyer_too_many_open_orders"
    assert refused.json()["error"]["details"]["words"][-1] == limits.WORDS["once_known"]["en"]
    handed_over(bazaar, client, first.json())
    part = first.json()["seller_orders"][0]
    problem = client.post(
        f"/me/orders/{first.json()['id']}/seller-orders/{part['id']}/problem",
        json={
            "problem_type": "damaged", "description": "The screen is broken",
            "wish": "all_back",
        },
    )  # fmt: skip
    assert problem.status_code in (200, 201), problem.text
    # The order takes no place any more, but the account is not known by it.
    assert orders(bazaar, who).status_code == 201
    again = orders(bazaar, who)
    assert error_code(again) == "new_buyer_too_many_open_orders"
    # One was handed over to them: what is missing is that its problem is settled.
    for language in ("en", "am"):
        said = orders(bazaar, who, language).json()["error"]["details"]["words"]
        assert said[-1] == limits.WORDS["once_settled"][language]


@pytest.mark.founders_new_account_days
def test_somebody_with_a_confirmed_number_reads_only_what_ends_their_own_limit(
    bazaar: Bazaar, db: DbSession
) -> None:
    who = bazaar.buyer()
    first = orders(bazaar, who)
    assert first.status_code == 201, first.text
    # As many at a time as everybody else since D-215, and nothing that promises more.
    assert [orders(bazaar, who).status_code for _ in range(2)] == [201, 201]
    refused = orders(bazaar, who)
    assert error_code(refused) == "too_many_open_orders"
    words = refused.json()["error"]["details"]["words"]
    assert words[1:] == [
        "You can have at most 3 open orders at a time.",
        "As soon as one of them is handed over to you, you can order again.",
    ]
    settings_store.set_setting(db, "risk.confirmed_max_order_value_santim", 5_000_000)
    db.commit()
    # A total that is too high for now says the sum and the same end.
    dear = bazaar.a.patch(
        f"/seller/{bazaar.a_id}/offers/{bazaar.a256['id']}", json={"price_santim": 6_000_000}
    )
    assert dear.status_code == 200
    handed_over(bazaar, who[0], first.json())
    who[0].delete(f"/cart/items/{bazaar.a128['id']}")
    add_to_cart(who[0], bazaar.a256["id"])
    refused = place_it(who[0], who[1], {"alpha": "seller_rider"})
    assert error_code(refused) == "new_buyer_order_too_large"
    words = refused.json()["error"]["details"]["words"]
    assert words[-1].endswith(limits.WORDS["from_day"]["am"].partition("{day}")[2])
    assert "ቴሌግራም" not in " ".join(words)


def test_a_guest_reads_the_code_only_where_the_order_was_placed(
    bazaar: Bazaar, db: DbSession
) -> None:
    visitor, placed = _guest_order(bazaar)
    add_to_cart(visitor, bazaar.a256["id"], 1)
    refused = _place(visitor, bazaar)
    assert (refused.status_code, error_code(refused)) == (409, "new_buyer_too_many_open_orders")
    said = refused.json()["error"]["details"]
    assert placed["order_code"] in " ".join(said["words"])
    assert (said["link"], said["link_words"]) == ("/lost-order", "Find my order")
    assert said["words"][-1] == "These are the limits for an order without an account."
    # Somebody else who types this number learns no code of it.
    stranger = _visitor("203.0.113.77")
    add_to_cart(stranger, bazaar.a256["id"], 1)
    other = _place(stranger, bazaar)
    assert error_code(other) == "new_buyer_too_many_open_orders"
    assert placed["order_code"] not in other.text

    # Nor how it stands: the words are the same before the shop has accepted it and after.
    def reads() -> list[str]:
        return list(_place(stranger, bazaar).json()["error"]["details"]["words"])

    before = reads()
    assert not any("cancel" in line for line in before)
    # Handed over: the next one goes, long before the 72 hours are over.
    part = _track(placed["tracking_path"])["seller_orders"][0]["id"]
    path = f"/seller/{bazaar.a_id}/orders/{part}"
    for step in ("confirm", "ready", "dispatch"):
        bazaar.a.post(f"{path}/{step}", json={})
        assert reads() == before, step
    code = _track(placed["tracking_path"])["seller_orders"][0]["handover_code"]
    assert bazaar.a.post(f"{path}/handover", json={"code": code}).status_code == 200
    assert _place(visitor, bazaar).status_code == 201


# -- an email address opens the orders on any phone ------------------------------------------------------


def test_whoever_has_only_telegram_reads_it_until_it_is_put_away(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _ = bazaar.buyer()
    assert (
        buyer.get("/me/news").json()["only_telegram"] is False
    )  # no Telegram here: nothing to say
    who = buyer.get("/me").json()["id"]
    db.execute(
        update(User).where(User.id == who)
        .values(telegram_id=7183, bound_telegram_id=7183, telegram_linked_at=func.now())
    )  # fmt: skip
    db.commit()
    assert buyer.get("/me/news").json()["only_telegram"] is True
    for _ in range(2):
        assert buyer.post("/me/orders/any-phone/close").status_code == 200
    assert buyer.get("/me/news").json()["only_telegram"] is False
    assert with_email(bazaar)[0].get("/me/news").json()["only_telegram"] is False
