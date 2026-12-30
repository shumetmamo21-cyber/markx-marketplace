"""D-187, Part 1 item 7: messages that said something which was not so.

Every test here fails on the code before D-187."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from markx.accounts.models import StaffRole
from markx.billing import payments
from markx.core.ethiopian import date_in_words
from markx.notifications import (
    email_texts,
    order_email,
    order_email_texts,
    shop_texts,
    staff_texts,
    texts,
)
from markx.notifications.models import Notification
from markx.orders import last_days, service
from markx.performance import service as performance
from markx.performance.models import SellerWeeklyReport
from markx.sellers.models import Seller, SellerMember
from markx.telegram_bot import keyboards
from tests.api.test_d127_team_invitations import _person
from tests.api.test_d175_a_shop_pays_its_bill import (
    FEE,
    NOVEMBER,
    OCTOBER,
    _age,
    _answer,
    _of,
    _paused,
    _say,
    _sent,
    _told,
    _work,
)
from tests.api.test_d184_the_clock_and_who_is_told import _accepted, _order, _run, at
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.factories import staff_client
from tests.money import say_where_shops_pay


@pytest.fixture
def bazaar(db: Session) -> Bazaar:
    made = Bazaar(db, stock=60)
    say_where_shops_pay(db)
    return made


@pytest.fixture
def finance(db: Session, bazaar: Bazaar) -> ApiClient:
    return staff_client(db, "0911000771", StaffRole.FINANCE)


def _of_template(db: Session, template: str) -> list[Notification]:
    db.rollback()
    return list(db.scalars(select(Notification).where(Notification.template == template)))


def _paused_shop(bazaar: Bazaar, db: Session, finance: ApiClient) -> str:
    bill = _sent(finance, db, bazaar.a_id)
    _age(db, bill, 22)
    assert _work(db) == 2  # the reminder, and the pause
    return bill


# -- a: after the third "I have paid" ------------------------------------------------------------


def test_after_nothing_came_twice_the_pause_no_longer_asks_for_the_press(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _paused_shop(bazaar, db, finance)
    assert _told(db, "bill.paused") == 1
    for reference in ("BFG7H2K1LM", "BFG7H2K1LN"):
        assert _say(bazaar.a, bazaar.a_id, bill, reference=reference).status_code == 200
        assert _answer(finance, bill, "nothing", words="Nothing of it.").status_code == 200
    # The third time it holds nothing back, whether the shop says it before the pause or after.
    assert _say(bazaar.a, bazaar.a_id, bill, reference="BFG7H2K1LP").status_code == 200
    assert _work(db, datetime.now(UTC) + payments.AFTER_NOTHING + timedelta(minutes=2)) == 1
    assert _paused(db, bazaar.a_id)
    assert (_told(db, "bill.paused"), _told(db, "bill.paused_nothing_came")) == (1, 1)
    told = _of_template(db, "bill.paused_nothing_came")[0]
    assert order_email.still_true(db, told.template, dict(told.params), datetime.now(UTC))
    for language, press in (("en", "press “I have paid”"), ("am", "«ከፍያለሁ»ን ይጫኑ")):
        assert press in texts.render_telegram("bill.paused", told.params, language)
        assert press not in texts.render_telegram(told.template, told.params, language)
        assert order_email_texts.subject(told.template, "", language)


# -- b: whoever handles the orders ---------------------------------------------------------------


def test_whoever_handles_the_orders_hears_that_they_stop_and_go_on_without_the_sum(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    people = {}
    for role, phone in (
        ("manager", "0911777001"), ("orders", "0911777002"),
        ("catalogue", "0911777003"), ("finance", "0911777004"),
    ):  # fmt: skip
        person = _person(phone)
        people[role] = uuid.UUID(person.get("/me").json()["id"])
        # Only one manager can be invited so far; every role is there.
        db.add(SellerMember(seller_id=uuid.UUID(bazaar.a_id), user_id=people[role], role=role))
        db.commit()
    bill = _paused_shop(bazaar, db, finance)
    stopped = _of_template(db, shop_texts.STOPPED)
    assert {one.user_id for one in stopped} == {people["manager"], people["orders"]}
    # Whoever sees the bills hears it with the bill, as before, and not twice.
    assert people["finance"] in {one.user_id for one in _of_template(db, "bill.paused")}
    for one in stopped:
        assert set(one.params) == {"seller_id", "shop_name"}  # no bill and no sum
        assert order_email.still_true(db, one.template, dict(one.params), datetime.now(UTC))
        for language in ("en", "am"):
            said = texts.render_telegram(one.template, one.params, language)
            assert "555" not in said
            assert "{" not in said
            by_email = order_email_texts.lines(one.template, one.params, language)
            assert by_email[-1] in said
        assert keyboards.for_notification(one.template, one.params, "en") is not None
    assert _answer_all(bazaar, finance, bill)
    goes_on = _of_template(db, shop_texts.GOES_ON)
    assert {one.user_id for one in goes_on} == {people["manager"], people["orders"]}
    assert not order_email.still_true(
        db, shop_texts.STOPPED, dict(stopped[0].params), datetime.now(UTC)
    )
    assert order_email.still_true(
        db, shop_texts.GOES_ON, dict(goes_on[0].params), datetime.now(UTC)
    )


def _answer_all(bazaar: Bazaar, finance: ApiClient, bill: str) -> bool:
    paid = finance.post(
        f"/admin/bills/{bill}/paid", json={"method": "telebirr", "reference": "BFG7H2K1LM"}
    )
    assert paid.status_code == 200, paid.text
    return True


def test_two_bills_stop_new_orders_and_they_hear_it_once(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    person = _person("0911777005")
    db.add(
        SellerMember(
            seller_id=uuid.UUID(bazaar.a_id), user_id=uuid.UUID(person.get("/me").json()["id"]),
            role="manager",
        )
    )  # fmt: skip
    db.commit()
    for month in (OCTOBER, NOVEMBER):
        _age(db, _sent(finance, db, bazaar.a_id, month), 22)
    assert _work(db) == 4
    assert (_told(db, "bill.paused"), _told(db, shop_texts.STOPPED)) == (2, 1)


def test_before_the_due_day_nothing_twice_is_said_in_the_reminder(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    for reference in ("BFG7H2K1LM", "BFG7H2K1LN"):
        assert _say(bazaar.a, bazaar.a_id, bill, reference=reference).status_code == 200
        assert _answer(finance, bill, "nothing", words="Nothing of it.").status_code == 200
    _age(db, bill, 15)
    assert _work(db, datetime.now(UTC) + payments.AFTER_NOTHING) == 1
    assert (_told(db, "bill.overdue"), _told(db, "bill.overdue_nothing_came")) == (0, 1)
    params = dict(_of_template(db, "bill.overdue_nothing_came")[0].params)
    assert "press" not in texts.render_telegram("bill.overdue_nothing_came", params, "en")
    assert order_email.still_true(db, "bill.overdue_nothing_came", params, datetime.now(UTC))


# -- c: a shop that has closed -------------------------------------------------------------------


def test_a_shop_that_has_closed_does_not_read_that_its_new_orders_are_stopped(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _sent(finance, db, bazaar.a_id)
    # Its finance member can open none of its pages any more: only the owner hears of it.
    money = uuid.UUID(_person("0911777006").get("/me").json()["id"])
    db.add(SellerMember(seller_id=uuid.UUID(bazaar.a_id), user_id=money, role="finance"))
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="closed"))
    db.commit()
    _age(db, bill, 22)
    assert _work(db) == 2
    assert (_told(db, "bill.overdue_closed"), _told(db, "bill.unpaid_closed")) == (1, 1)
    assert (_told(db, "bill.overdue"), _told(db, "bill.paused")) == (0, 0)
    assert _told(db, shop_texts.STOPPED) == 0
    assert not _paused(db, bazaar.a_id)
    assert _work(db) == 0  # each once
    params = dict(_of_template(db, "bill.unpaid_closed")[0].params)
    assert order_email.still_true(db, "bill.unpaid_closed", params, datetime.now(UTC))
    assert not order_email.still_true(db, "bill.overdue", params, datetime.now(UTC))
    for template in ("bill.overdue_closed", "bill.unpaid_closed"):
        assert "order" not in texts.render_telegram(template, params, "en").replace("“", "")
    # It pays: nothing says that it sells again.
    assert _answer_all(bazaar, finance, bill)
    assert (_told(db, "bill.paid"), _told(db, "bill.paid_open_again")) == (1, 0)
    assert (_told(db, "bill.resumed"), _told(db, shop_texts.GOES_ON)) == (0, 0)


def test_a_shop_that_closed_while_it_was_stopped_does_not_read_that_it_sells_again(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _paused_shop(bazaar, db, finance)
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="closed"))
    db.commit()
    assert _answer_all(bazaar, finance, bill)
    assert (_told(db, "bill.paid"), _told(db, "bill.paid_open_again")) == (1, 0)
    assert not _paused(db, bazaar.a_id)


# -- d: one message for a payment ----------------------------------------------------------------


def test_a_payment_that_opens_the_shop_again_is_one_message(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _paused_shop(bazaar, db, finance)
    part = finance.post(
        f"/admin/bills/{bill}/paid",
        json={"method": "telebirr", "reference": "BFG7H2K1LM", "amount_santim": 20_000,
              "seen_santim": 0},
    )  # fmt: skip
    assert part.status_code == 200, part.text
    assert not _paused(db, bazaar.a_id)
    assert (_told(db, "bill.part_open_again"), _told(db, "bill.part")) == (1, 0)
    assert _told(db, "bill.resumed") == 0
    # The rest, while nothing is stopped: the payment alone.
    rest = finance.post(
        f"/admin/bills/{bill}/paid",
        json={"method": "telebirr", "reference": "BFG7H2K1LN", "amount_santim": FEE - 20_000,
              "seen_santim": 20_000},
    )  # fmt: skip
    assert rest.status_code == 200, rest.text
    assert _of(db, bill).status == "paid"
    assert (_told(db, "bill.paid"), _told(db, "bill.paid_open_again")) == (1, 0)


def test_a_message_that_comes_late_does_not_say_that_a_shop_sells_which_another_bill_stopped(
    bazaar: Bazaar, db: Session, finance: ApiClient
) -> None:
    bill = _paused_shop(bazaar, db, finance)
    assert _answer_all(bazaar, finance, bill)
    params = dict(_of_template(db, "bill.paid_open_again")[0].params)
    assert order_email.as_it_stands(db, "bill.paid_open_again", params) == "bill.paid_open_again"
    second = _sent(finance, db, bazaar.a_id, NOVEMBER)
    _age(db, second, 22)
    assert _work(db) == 2
    # The payment is still told, without the words that are not so any more.
    assert order_email.still_true(db, "bill.paid_open_again", params, datetime.now(UTC))
    assert order_email.as_it_stands(db, "bill.paid_open_again", params) == "bill.paid"
    assert order_email.as_it_stands(db, "bill.part_open_again", params) == "bill.part"
    assert order_email.as_it_stands(db, "bill.paused", params) == "bill.paused"


# -- g: dates ------------------------------------------------------------------------------------


def test_no_message_writes_a_day_as_2027_09_13() -> None:
    day = date(2027, 9, 13)
    assert date_in_words(day, "en") == "13 Sept 2027"
    assert date_in_words(day, "am") == "2 መስከረም 2020 (13 ሴፕቴ 2027)"
    numbers = {"hidden": 2, "soon": 3, "limit_days": 14, "first_day": day.isoformat()}
    week = {
        "week_start": day.isoformat(), "orders_received": 4, "orders_confirmed": 3,
        "completed": 2, "prices_to_confirm": 1,
    }  # fmt: skip
    for language, words in (("en", "13 Sept 2027"), ("am", "2 መስከረም 2020 (13 ሴፕቴ 2027)")):
        said = [
            texts.render_telegram("seller.weekly_report", week, language),
            texts.render_telegram("seller.prices_ending", numbers, language),
            texts.render_telegram("seller.prices_hidden_and_ending", numbers, language),
            staff_texts.list_line(
                {"key": next(iter(staff_texts.LISTS)), "count": 2, "since": day.isoformat()},
                language,
            ),
            email_texts.prices_email(
                to="shop@example.com", language=language, template="seller.prices_ending",
                hidden=0, soon=3, first_day=day, limit_days=14, seller_id=uuid.uuid4(),
                contact="", origin="https://example.com",
            ).text,
        ]  # fmt: skip
        for one in said:
            assert words in one, one
            assert "2027-09-13" not in one


# -- k: the figures of a week --------------------------------------------------------------------


def test_the_figures_of_a_week_come_on_monday_morning(bazaar: Bazaar, db: Session) -> None:
    db.execute(update(Seller).values(created_at=datetime.now(UTC) - timedelta(days=30)))
    db.commit()
    today = datetime.now(last_days.ADDIS_ABABA).date()
    monday = today + timedelta(days=7 - today.weekday())
    midnight = datetime(monday.year, monday.month, monday.day, 0, 5, tzinfo=last_days.ADDIS_ABABA)
    db.execute(SellerWeeklyReport.__table__.delete())
    db.commit()
    for hours in (0, 3, 7):
        assert _run(db, performance.send_weekly_reports, midnight + timedelta(hours=hours)) == 0
    assert _told(db, "seller.weekly_report") == 0
    assert _run(db, performance.send_weekly_reports, midnight + timedelta(hours=8)) > 0
    assert _told(db, "seller.weekly_report") > 0


# -- l: a reminder, while the shop takes a break ---------------------------------------------------


@pytest.mark.parametrize("by", ["shop", "markx"])
def test_a_reminder_to_pick_goods_up_says_that_the_shop_takes_a_break(
    bazaar: Bazaar, db: Session, by: str
) -> None:
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(0, "00:02"))
    back = (at(9, "12:00")).date()
    db.execute(
        update(Seller)
        .where(Seller.id == uuid.UUID(bazaar.a_id))
        .values(away_since=at(1, "09:00"), away_by=by, back_on=back if by == "shop" else None)
    )
    db.commit()
    assert _run(db, service.remind_of_the_last_days, at(2, "12:00")) == 1
    params = dict(_of_template(db, last_days.PICK_UP_WAITS)[0].params)
    assert params["away_back_on"] == (back.isoformat() if by == "shop" else "")
    assert "closed_until" not in params
    english = texts.render_telegram(last_days.PICK_UP_WAITS, params, "en")
    assert "The shop is taking a break." in english
    assert ("It is back on" in english) == (by == "shop")
    assert "Call it before you go there." in english
    assert "ሱቁ ለጊዜው ዝግ ነው።" in texts.render_telegram(last_days.PICK_UP_WAITS, params, "am")


def test_nobody_is_told_of_a_break_that_is_over(bazaar: Bazaar, db: Session) -> None:
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(0, "00:02"))
    assert _run(db, service.remind_of_the_last_days, at(2, "12:00")) == 1
    params: dict[str, Any] = dict(_of_template(db, last_days.PICK_UP_WAITS)[0].params)
    assert "away_back_on" not in params
    # And one whose day has come says nothing of it, also before the hourly job has looked.
    db.execute(
        update(Seller)
        .where(Seller.id == uuid.UUID(bazaar.a_id))
        .values(away_since=at(1, "09:00"), away_by="shop", back_on=at(11, "12:00").date())
    )
    db.commit()
    assert _run(db, service.remind_of_the_last_days, at(11, "12:00")) == 1
    said = dict(_of_template(db, last_days.PICK_UP_LAST)[0].params)
    assert "away_back_on" not in said
