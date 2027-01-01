"""D-206: small things that people would notice. Each test fails on the code before it."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.admin import earnings
from markx.billing import service as billing
from markx.billing.models import SellerBill
from markx.notifications import order_email_texts, texts
from markx.notifications.models import Notification
from markx.orders import service as orders
from markx.orders.models import ReceivedQuestion, SellerOrder
from markx.payments.models import CommissionRule
from markx.telegram_bot import keyboards
from markx.telegram_bot import service as bot
from markx.telegram_bot import texts as bot_texts
from tests.api.test_d115_digital import _digital
from tests.api.test_d116_fees_and_bills import _complete, _migration
from tests.api.test_d119_email_sign_in import _buyer_with_an_order
from tests.api.test_d132_paying_for_a_digital_item import Bought, _say_paid
from tests.api.test_telegram_bot import _say
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.factories import (
    add_to_cart,
    new_idempotency_key,
    say_where_buyers_pay,
    staff_client,
)
from tests.money import say_where_shops_pay

TG = 720_206_001


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _told(db: DbSession, client: ApiClient, template: str) -> int:
    db.rollback()
    me = uuid.UUID(client.get("/me").json()["id"])
    return int(
        db.scalar(
            select(func.count()).where(
                Notification.user_id == me, Notification.template == template
            )
        )
        or 0
    )


# -- 1. a digital order that nobody said was paid ----------------------------------------------------


def _later(db: DbSession, days: int = 15) -> int:
    ended = orders.cancel_overdue_fulfilment(db, now=datetime.now(UTC) + timedelta(days=days))
    db.commit()
    return ended


def test_it_ends_without_a_question(bazaar: Bazaar, db: DbSession) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911222333")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert _later(db) == 1
    assert bought.part()["status"] == "cancelled"
    assert db.scalar(select(func.count()).select_from(ReceivedQuestion)) == 0
    assert _told(db, bought.buyer, "order.digital_ended_nobody_paid") == 1
    assert _told(db, bought.buyer, "order.cancelled_not_fulfilled") == 0
    code = bought.order["code"]
    for language, asks in (("en", "Did you get"), ("am", "ደርሶዎታል")):
        said = texts.render_telegram(
            "order.digital_ended_nobody_paid", {"order_code": code}, language
        )
        assert code in said
        assert asks not in said
        # Whoever did pay and pressed nothing is not left alone, and is not asked to pay again.
        assert {"en": "contact", "am": "ድጋፍን"}[language] in said
        assert {"en": "order it again", "am": "ማዘዝ ይችላሉ"}[language] not in said
        assert code in order_email_texts.subject("order.digital_ended_nobody_paid", code, language)


def test_who_said_that_it_is_paid_is_not_ended_and_goods_are_asked_about_as_before(
    bazaar: Bazaar, db: DbSession
) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911222333")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert _say_paid(bought).status_code == 200
    buyer, order = _buyer_with_an_order(bazaar, "goods@example.com", ip="203.0.113.44")
    part = str(order["seller_orders"][0]["id"])
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm", json={}).status_code == 200
    assert _later(db) == 1
    assert bought.part()["status"] == "confirmed"
    assert _told(db, buyer, "order.cancelled_not_fulfilled") == 1
    assert db.scalar(select(func.count()).select_from(ReceivedQuestion)) == 1


# -- 2. the bot --------------------------------------------------------------------------------------


def _with_telegram(db: DbSession, client: ApiClient, telegram_id: int = TG) -> None:
    me = uuid.UUID(client.get("/me").json()["id"])
    db.execute(
        update(User)
        .where(User.id == me)
        .values(
            telegram_id=telegram_id, bound_telegram_id=telegram_id,
            telegram_linked_at=datetime.now(UTC), language="en",
        )
    )  # fmt: skip
    db.commit()


@pytest.mark.usefixtures("telegram_linking")
def test_orders_shows_a_buyer_the_own_orders(bazaar: Bazaar, db: DbSession) -> None:
    buyer, order = _buyer_with_an_order(bazaar, "buyer@example.com")
    _with_telegram(db, buyer)
    answer = _say(TG, "/orders")
    assert f"{order['code']}, Alpha: waiting for the shop" in answer["text"]
    # Never what was bought: that stands on the page alone (F-26).
    assert "Galaxy" not in answer["text"]
    first = answer["reply_markup"]["inline_keyboard"][0][0]
    assert order["code"] in first["text"]
    assert f"orders/{order['id']}" in str(first)
    # One that is over is not among them, and the way to all stands there.
    part = order["seller_orders"][0]["id"]
    assert buyer.post(f"/me/orders/{order['id']}/seller-orders/{part}/cancel", json={}).is_success
    nothing = _say(TG, "/orders")
    assert nothing["text"] == bot_texts.say("my_orders_none", "en")
    assert bot_texts.say("btn_my_orders", "en") in str(nothing["reply_markup"])


def test_the_weekly_message_asks_for_prices_only_when_there_are_some() -> None:
    said: dict[str, Any] = {
        "seller_id": str(uuid.uuid4()), "week_start": "2026-12-21", "orders_received": 4,
        "orders_confirmed": 3, "completed": 2, "prices_to_confirm": 0,
    }  # fmt: skip
    for language in ("en", "am"):
        quiet = texts.render_telegram("seller.weekly_report", said, language)
        assert "/checkin" not in quiet
        asks = texts.render_telegram(
            "seller.weekly_report", {**said, "prices_to_confirm": 5}, language
        )
        assert "/checkin" in asks
        for text in (quiet, asks):
            assert "4" in text
        button = keyboards.for_notification("seller.weekly_report", said, language)
        assert "checkin" not in str(button)
        assert "checkin" in str(
            keyboards.for_notification(
                "seller.weekly_report", {**said, "prices_to_confirm": 5}, language
            )
        )


@pytest.mark.usefixtures("telegram_linking")
def test_orders_says_what_an_accepted_digital_order_waits_for_and_that_there_are_more(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911222333")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    _with_telegram(db, bought.buyer)
    answer = _say(TG, "/orders")
    assert bot_texts.say("mine_confirmed_digital", "en") in answer["text"]
    assert bot_texts.say("my_orders_more", "en") not in answer["text"]
    # A second one, where the bot shows one alone.
    monkeypatch.setattr(bot, "INBOX_LIMIT", 1)
    add_to_cart(bought.buyer, _digital(bazaar, "key")["offer_id"], 1)
    quote = bought.buyer.post("/checkout/quote", json={"deliveries": []}).json()
    second = bought.buyer.post(
        "/checkout",
        json={"deliveries": [], "payment_method": "telebirr",
              "expected_total_santim": quote["grand_total_santim"],
              "idempotency_key": new_idempotency_key()},
    )  # fmt: skip
    assert second.status_code == 201, second.text
    assert bot_texts.say("my_orders_more", "en") in _say(TG, "/orders")["text"]


# -- 3. staff ---------------------------------------------------------------------------------------


def test_an_order_is_found_without_its_two_letters(bazaar: Bazaar) -> None:
    _, order = _buyer_with_an_order(bazaar, "buyer@example.com")
    code = order["code"]
    for typed in (code, code[3:], code.replace("-", ""), code[3:].lower()):
        found = bazaar.staff.get(f"/admin/orders/{typed}")
        assert (found.status_code, found.json().get("code")) == (200, code), typed
    assert bazaar.staff.get("/admin/orders/AAAAAA").status_code == 404
    assert bazaar.staff.get("/admin/orders/nonsense").status_code == 422


def test_whoever_heard_that_a_review_is_hidden_hears_that_it_is_there_again(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, order = _buyer_with_an_order(bazaar, "buyer@example.com")
    part = order["seller_orders"][0]
    _complete(bazaar, buyer, order, str(part["id"]))
    written = buyer.post(
        f"/me/orders/{order['id']}/items/{part['items'][0]['id']}/review",
        json={"product_rating": 4, "seller_rating": 5, "body": "Good."},
    )
    assert written.status_code == 201, written.text
    review = written.json()["id"]
    staff = staff_client(db, "0911888206")
    for action, hidden, shown in (("hide", 1, 0), ("publish", 1, 1)):
        done = staff.post(
            f"/admin/reviews/{review}/moderate", json={"action": action, "reason": "Looked at it."}
        )
        assert done.status_code == 200, done.text
        assert _told(db, buyer, "review.hidden") == hidden
        assert _told(db, buyer, "review.shown_again") == shown


# -- 4. a shop --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "template", ["bill.more_time", "bill.more_time_open_again", "bill.more_time_still_stopped"]
)
def test_more_time_for_a_bill_says_how_to_pay(template: str) -> None:
    params = {order_email_texts.WHERE_TO_PAY: "telebirr 0911 000 111\nCBE 1000123"}
    for language, how in (("en", "how to pay"), ("am", "እንዴት")):
        said = order_email_texts.lines(template, params, language)
        assert "telebirr 0911 000 111" in said
        assert "CBE 1000123" in said
        assert how in " ".join(said)


def test_the_list_of_orders_has_what_the_buyer_said(bazaar: Bazaar) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, "0911222333")
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert _say_paid(bought).status_code == 200
    (row,) = bazaar.a.get(f"/seller/{bazaar.a_id}/orders", params={"status": "confirmed"}).json()
    assert [claim["answer"] for claim in row["digital_payment"]["claims"]] == [None]


# -- 5. what MarkX earns ----------------------------------------------------------------------------


def test_today_shows_the_founder_what_markx_earns(bazaar: Bazaar, db: DbSession) -> None:
    """Worked out by hand: two sales of 18,500 birr this month, one of them in a founding month; one
    last month, which is billed and partly paid."""
    nothing = bazaar.staff.get("/admin/today").json()["earnings"]
    assert [one["sales"] for one in nothing] == [0, 0]
    now = datetime.now(UTC)
    this, last = billing.month_of(now), billing.previous_month(billing.month_of(now))
    assert _migration().add_founders_rule(db.connection()) is True  # 3%
    say_where_shops_pay(db)
    parts = []
    for number in range(3):
        if number == 2:  # from now on the shop is in its founding months
            db.add(
                CommissionRule(
                    scope="founding", payment_kind="direct", seller_id=uuid.UUID(bazaar.a_id),
                    rate_bps=0, valid_from=now - timedelta(minutes=5),
                    valid_to=now + timedelta(days=90),
                )
            )  # fmt: skip
            db.commit()
        buyer, order = _buyer_with_an_order(
            bazaar, f"buyer{number}@example.com", ip=f"203.0.113.{60 + number}"
        )
        part = str(order["seller_orders"][0]["id"])
        _complete(bazaar, buyer, order, part)
        parts.append(uuid.UUID(part))
    value = db.scalar(select(SellerOrder.items_total_santim).where(SellerOrder.id == parts[0]))
    assert value is not None
    fee = value * 3 // 100
    # The second was a day before the month began.
    begun = billing.month_bounds(this)[0]
    for part, when in zip(parts, (now, begun - timedelta(days=1), now), strict=True):
        db.execute(update(SellerOrder).where(SellerOrder.id == part).values(completed_at=when))
    bill = SellerBill(
        seller_id=uuid.UUID(bazaar.a_id), month=last, status="sent", sales_santim=value,
        fees_santim=fee, reversals_santim=0, credit_santim=0, total_santim=fee, came_santim=100_00,
        sent_at=now,
        due_at=now + timedelta(days=14),
    )  # fmt: skip
    db.add(bill)
    db.commit()
    got = bazaar.staff.get("/admin/today").json()["earnings"]
    assert [one["month"] for one in got] == [this.isoformat(), last.isoformat()]
    mine = {k: v for k, v in got[0].items() if k != "month"}
    assert mine == {
        "sales": 2, "sales_santim": 2 * value, "fee_santim": 2 * fee, "free_santim": fee,
        "billed_santim": 0, "paid_santim": 0,
    }  # fmt: skip
    before = {k: v for k, v in got[1].items() if k != "month"}
    assert before == {
        "sales": 1, "sales_santim": value, "fee_santim": fee, "free_santim": 0,
        "billed_santim": fee, "paid_santim": 100_00,
    }  # fmt: skip


def test_nobody_else_reads_it(bazaar: Bazaar, db: DbSession) -> None:
    from markx.accounts.models import StaffRole

    for number, role in enumerate((StaffRole.FINANCE, StaffRole.SUPPORT, StaffRole.OPERATIONS)):
        other = staff_client(db, f"091188821{number}", role)
        assert other.get("/admin/today").json()["earnings"] is None
    assert earnings.both(db, datetime.now(UTC))[0].sales == 0
