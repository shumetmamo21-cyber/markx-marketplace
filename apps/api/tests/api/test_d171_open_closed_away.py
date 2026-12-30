"""D-171: every shop has its hours, says that it is away, and rests on a day of rest. Every test
here fails on the code before D-171."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.notifications.models import Notification
from markx.notifications.push import read_dev_push_outbox
from markx.offers import reminders
from markx.offers import service as offers
from markx.offers.models import Offer, PriceReminder
from markx.orders import desk
from markx.orders import service as orders
from markx.orders.models import SellerOrder
from markx.search.models import SearchDocument
from markx.sellers import opening
from markx.sellers.hours import ADDIS_ABABA
from markx.sellers.models import Seller
from markx.worker import outbox
from markx.worker.runner import run_once
from tests import telegram_play as tg
from tests.api.test_d166_news_reach_whoever_has_no_telegram import _set
from tests.bazaar import A_PHONE, Bazaar, stock
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    checkout,
    make_offer,
    make_product,
    make_seller,
)  # fmt: skip
from tests.standins.smtp import SmtpStandIn

ALL_DAY = {"open": "00:00", "close": "24:00"}


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


def _today() -> date:
    return datetime.now(ADDIS_ABABA).date()


def _day(ahead: int) -> str:
    return (_today() + timedelta(days=ahead)).isoformat()


def _by_day() -> datetime:
    """Noon today: the welcome comes from eight in the morning on."""
    return datetime.combine(_today(), time(12), ADDIS_ABABA).astimezone(UTC)


def _midnight(ahead: int) -> datetime:
    return datetime.combine(_today() + timedelta(days=ahead), time(0), ADDIS_ABABA)


def _week(*closed: int, hours: dict[str, str] | None = None) -> list[dict[str, str] | None]:
    """Open day and night but on the days that are so many ahead of today."""
    weekdays = {(_today() + timedelta(days=ahead)).weekday() for ahead in closed}
    return [None if day in weekdays else (hours or ALL_DAY) for day in range(7)]


def _say(shop: ApiClient, shop_id: str, week: Any) -> dict[str, Any]:
    said = shop.put(f"/seller/{shop_id}/hours", json={"week": week})
    assert said.status_code == 200, said.text
    return dict(said.json())


def _order(buyer: ApiClient, address: str) -> dict[str, Any]:
    placed = checkout(buyer, address, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    return dict(placed.json())


def _offers(bazaar: Bazaar) -> list[dict[str, Any]]:
    page = ApiClient().get(f"/catalog/products/{bazaar.product['slug']}/offers").json()
    return [one for one in page["offers"] if one["variant_id"] == bazaar.v128]


def _alpha(bazaar: Bazaar) -> dict[str, Any]:
    return next(one for one in _offers(bazaar) if one["store_slug"] == "alpha")


# -- 1: its hours ---------------------------------------------------------------------------------


@pytest.mark.new_shops_have_hours
def test_a_new_shop_begins_with_monday_to_saturday(bazaar: Bazaar, db: DbSession) -> None:
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()
    usual = {"open": "08:00", "close": "20:00", "break_from": None, "break_to": None}
    assert page["week"] == [usual] * 6 + [None]
    # Its own hours are still to be said: that is one of its first steps, and its own words stand.
    assert page["said"] is False
    steps = {one["key"]: one["done"] for one in bazaar.a.get(f"/seller/{bazaar.a_id}/first-steps").json()}  # fmt: skip
    assert steps["hours"] is False
    shown = ApiClient().get("/catalog/stores/alpha").json()
    assert (shown["week_hours"][6], shown["hours_said"]) == (None, False)
    _say(bazaar.a, bazaar.a_id, [usual] * 7)
    steps = {one["key"]: one["done"] for one in bazaar.a.get(f"/seller/{bazaar.a_id}/first-steps").json()}  # fmt: skip
    assert steps["hours"] is True
    # The founder may let new shops begin with Sunday.
    settings_store.set_setting(db, "sellers.new_shop_open_on_sunday", True)
    db.commit()
    shop, shop_id = make_seller(bazaar.staff, "0911000003", tin="0000000003", trade_name="Gamma")
    assert shop.get(f"/seller/{shop_id}/hours").json()["week"] == [usual] * 7


def test_nothing_changes_for_a_shop_that_has_said_no_hours(bazaar: Bazaar, db: DbSession) -> None:
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()
    assert (page["week"], page["opening"]) == (None, None)
    assert page["usual"]["open"] == "08:00"
    offer = _alpha(bazaar)
    assert (offer["opening"], offer["takes_orders"]) == (None, True)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    _order(buyer, address)
    db.rollback()
    part = db.scalars(select(SellerOrder)).one()
    usual = orders.opening.Hours(orders.opening.everyday(8, 20))
    # Since D-184 the end counts from the opening on when it comes while the shop is closed.
    expected = usual.answer_until(part.created_at, 30, 120, timedelta(days=3))
    assert abs(part.response_deadline - expected) < timedelta(seconds=2)


@pytest.mark.parametrize(
    ("day", "code"),
    [
        ({"open": "18:00", "close": "08:00"}, "hours_end_before_begin"),
        ({"open": "08:00", "close": "18:00", "break_from": "07:00", "break_to": "09:00"}, "hours_break_outside"),
    ],
)  # fmt: skip
def test_hours_that_cannot_be_are_refused(bazaar: Bazaar, day: dict[str, str], code: str) -> None:
    path = f"/seller/{bazaar.a_id}/hours"
    week = [ALL_DAY, day, *([None] * 5)]
    refused = bazaar.a.put(path, json={"week": week})
    assert (refused.status_code, error_code(refused)) == (422, code)
    assert refused.json()["error"]["details"]["day"] == 1
    refused = bazaar.a.put(path, json={"week": [None] * 7})
    assert error_code(refused) == "hours_closed_all_week"
    # Not another shop's, and nobody who may not change the shop.
    other = f"/seller/{bazaar.b_id}/hours"
    assert bazaar.a.put(other, json={"week": [ALL_DAY] * 7}).status_code == 404  # fmt: skip


# -- 2 and 4: the time to answer, and what the buyer sees before ordering ------------------------------


def test_the_time_to_answer_runs_only_while_the_shop_is_open(bazaar: Bazaar, db: DbSession) -> None:
    _say(bazaar.a, bazaar.a_id, _week(0))  # closed today, open from tomorrow on
    offer = _alpha(bazaar)
    assert offer["takes_orders"] is True
    assert offer["opening"]["state"] == "closed"
    assert datetime.fromisoformat(offer["opening"]["opens_at"]) == _midnight(1)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    (group,) = buyer.get("/cart").json()["groups"]
    assert group["opening"]["state"] == "closed"
    order = _order(buyer, address)
    (part,) = order["seller_orders"]
    assert part["opening"]["state"] == "closed"
    assert datetime.fromisoformat(part["response_deadline"]) == _midnight(1) + timedelta(hours=2)
    # The buyer's message says it too, in their language.
    said = db.scalars(select(Notification).where(Notification.template == "order.placed")).one()
    assert datetime.fromisoformat(said.params["opens_at"]) == _midnight(1)
    from markx.notifications.texts import render_telegram

    opens = _midnight(1)
    assert f"It opens on {opens:%A}, {opens.day} {opens:%B} and answers then." in (
        render_telegram("order.placed", said.params, "en")
    )
    later = {**said.params, "opens_at": "2027-01-04T05:30:00+00:00"}
    amharic = render_telegram("order.placed", later, "am")
    assert "ሰኞ፣ 26 ታኅሣሥ (4/1) ጥዋት 2:30 ይከፈታል፤ ያኔ መልስ ይሰጣል።" in amharic
    # Nobody is reminded and nothing passes before that; and it answers when it likes.
    now = datetime.now(UTC)
    assert orders.remind_approaching_deadline(db, now=now) == 0
    assert orders.expire_unanswered_orders(db, now=_midnight(1) + timedelta(minutes=119)) == 0
    assert orders.remind_approaching_deadline(db, now=_midnight(1) + timedelta(minutes=99)) == 0
    assert orders.remind_approaching_deadline(db, now=_midnight(1) + timedelta(minutes=111)) == 1


def test_no_order_waits_longer_than_three_days(bazaar: Bazaar, db: DbSession) -> None:
    _say(bazaar.a, bazaar.a_id, _week(0, 1, 2, 3))
    offer = _alpha(bazaar)
    assert offer["takes_orders"] is False
    assert datetime.fromisoformat(offer["opening"]["orders_from"]) == _midnight(1)
    # It stands behind the shop that can be ordered from now, though it was no further before.
    assert [one["store_slug"] for one in _offers(bazaar)] == ["beta", "alpha"]
    buyer, address = bazaar.buyer()
    refused = buyer.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1})
    assert (refused.status_code, error_code(refused)) == (409, "shop_takes_no_orders")
    # What lay in the cart before stays there, and the cart says why it cannot be ordered.
    _say(bazaar.a, bazaar.a_id, _week(0))
    add_to_cart(buyer, bazaar.a128["id"])
    _say(bazaar.a, bazaar.a_id, _week(0, 1, 2, 3))
    cart = buyer.get("/cart").json()
    assert cart["can_check_out"] is False
    assert cart["groups"][0]["items"][0]["problem"] == "shop_takes_no_orders"
    # The founder's setting decides.
    settings_store.set_setting(db, "orders.longest_wait_days", 5)
    db.commit()
    assert _alpha(bazaar)["takes_orders"] is True
    assert buyer.get("/cart").json()["can_check_out"] is True
    _order(buyer, address)


def test_what_counts_against_a_shop_leaves_out_the_days_it_is_closed(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Accepted two days ago, and closed yesterday: it has not lain for a day of the shop's."""
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    part = _order(buyer, address)["seller_orders"][0]["id"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm").status_code == 200
    now = datetime.now(UTC)
    db.execute(update(SellerOrder).values(confirmed_at=now - timedelta(hours=30)))
    db.commit()
    assert desk.how_many_need_somebody(db, now)[0] == 1
    yesterday = (_today() - timedelta(days=1)).weekday()
    _say(bazaar.a, bazaar.a_id, [None if day == yesterday else ALL_DAY for day in range(7)])
    db.rollback()
    assert desk.how_many_need_somebody(db, now)[0] == 0
    # Its accepted orders go on while it is away, so its absence is no excuse.
    db.execute(update(SellerOrder).values(confirmed_at=now - timedelta(hours=60)))
    db.commit()
    assert bazaar.a.put(f"/seller/{bazaar.a_id}/away", json={"back_on": _day(3)}
    ).status_code == 200  # fmt: skip
    db.rollback()
    assert desk.how_many_need_somebody(db, now)[0] == 1


def test_the_time_of_an_answer_is_the_shops_own(bazaar: Bazaar, db: DbSession) -> None:
    _say(bazaar.a, bazaar.a_id, _week(0))
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    part = _order(buyer, address)["seller_orders"][0]["id"]
    db.execute(update(SellerOrder).values(created_at=datetime.now(UTC) - timedelta(seconds=90)))
    db.commit()
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm").status_code == 200
    figures = bazaar.a.get(f"/seller/{bazaar.a_id}/performance").json()
    figures = figures.get("figures", figures)
    assert figures["median_minutes_to_confirm"] == 0  # it was closed all the while


# -- 3: away --------------------------------------------------------------------------------------


def _away(bazaar: Bazaar, ahead: int) -> Any:
    return bazaar.a.put(f"/seller/{bazaar.a_id}/away", json={"back_on": _day(ahead)})


def test_a_shop_goes_away_and_comes_back_by_itself(bazaar: Bazaar, db: DbSession) -> None:
    # First it answers what waits.
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    order = _order(buyer, address)
    refused = _away(bazaar, 4)
    assert (refused.status_code, error_code(refused)) == (409, "orders_wait_for_answer")
    part = order["seller_orders"][0]["id"]
    named = [{"seller_order_id": part, "order_code": order["code"]}]
    assert refused.json()["error"]["details"]["orders"] == named
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()["waiting"] == named
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm").status_code == 200

    for ahead in (0, 31):
        assert error_code(_away(bazaar, ahead)) == "away_day_out_of_range"
    page = _away(bazaar, 4).json()
    assert (page["back_on"], page["away_by"]) == (_day(4), "shop")
    # Its goods can be seen, with the day, behind those that can be ordered.
    offer = _alpha(bazaar)
    assert (offer["takes_orders"], offer["in_stock"], offer["is_default"]) == (False, True, False)
    assert (offer["opening"]["state"], offer["opening"]["back_on"]) == ("away", _day(4))
    assert _offers(bazaar)[0]["store_slug"] == "beta"
    # What it accepted goes on.
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/ready").status_code == 200
    # The day comes: the worker opens it and tells it, once.
    run_once(datetime.now(UTC), outbox_limit=None)
    assert _alpha(bazaar)["takes_orders"] is False
    db.execute(update(Seller).where(Seller.id == bazaar.a_id).values(back_on=_today()))
    db.commit()
    assert _alpha(bazaar)["takes_orders"] is True  # also before the worker came
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()
    assert (page["away_since"], page["back_on"]) == (None, None)
    # Before eight nobody is woken for it.
    opening.refresh(db, _by_day().replace(hour=3))
    assert db.scalar(select(Seller.away_since).where(Seller.id == bazaar.a_id)) is not None
    assert opening.refresh(db, _by_day()) == 1
    db.commit()
    assert opening.refresh(db, _by_day()) == 0
    told = db.scalars(select(Notification).where(Notification.template == "seller.back_open")).all()
    assert [one.params["shop_name"] for one in told] == ["Alpha"]
    seller = db.get(Seller, bazaar.a_id, populate_existing=True)
    assert seller is not None
    assert (seller.away_since, seller.orders_from) == (None, None)
    kinds = db.scalars(select(AuditLog.action).where(AuditLog.action.like("seller.%a%k"))).all()
    assert "seller.back" in kinds


def test_it_comes_back_before_with_one_press(bazaar: Bazaar) -> None:
    assert _away(bazaar, 9).status_code == 200
    for _ in range(2):  # pressed twice, it stays
        page = bazaar.a.post(f"/seller/{bazaar.a_id}/back").json()
        assert (page["away_since"], page["back_on"]) == (None, None)
    assert _alpha(bazaar)["takes_orders"] is True


def test_nobody_warns_a_shop_that_is_away_and_its_goods_stay(bazaar: Bazaar, db: DbSession) -> None:
    now = datetime.now(UTC)
    assert _away(bazaar, 20).status_code == 200
    db.execute(update(Offer).values(price_confirmed_at=now - timedelta(days=40)))
    db.commit()
    alpha, beta = (reminders.where_it_stands(db, one, now) for one in (bazaar.a_id, bazaar.b_id))
    assert (alpha.template, beta.template is None) == (None, False)
    for days in (0, 1, 9):
        with_day = now + timedelta(days=days)
        offers.mark_stale_offers(db, now=with_day)
        reminders.send_price_reminders(db, with_day.replace(hour=9))
    db.commit()
    of_shop = dict(db.execute(select(Offer.seller_id, Offer.status)).all())
    assert {str(shop): status for shop, status in of_shop.items()} == {
        bazaar.a_id: "active", bazaar.b_id: "stale",
    }  # fmt: skip


def test_cards_and_the_search_say_it_and_put_it_behind(bazaar: Bazaar, db: DbSession) -> None:
    assert bazaar.b.post(f"/seller/{bazaar.b_id}/offers/{bazaar.b128['id']}/pause").status_code == 200  # fmt: skip
    outbox.drain(limit=None)
    assert _away(bazaar, 5).status_code == 200
    outbox.drain(limit=None)
    found = ApiClient().get("/search", params={"q": "samsung"}).json()
    (card,), (facts,) = found["results"], found["on_cards"]
    assert (card["in_stock"], card["min_price_santim"]) == (False, 1_850_000)
    assert (facts["takes_orders"], facts["price_santim"]) == (False, 1_850_000)
    assert datetime.fromisoformat(facts["orders_from"]) == _midnight(5)
    assert ApiClient().get("/search/shelves").json()["popular"] == []


# -- in the bot -----------------------------------------------------------------------------------

OWNER_TG = 717_000_001


def _buttons(answer: dict[str, Any]) -> list[str]:
    rows = answer["reply_markup"]["inline_keyboard"]
    return [one["callback_data"] for row in rows for one in row if "callback_data" in one]


def test_away_and_back_in_the_bot(bazaar: Bazaar, db: DbSession) -> None:
    _set(db, A_PHONE, telegram_id=OWNER_TG)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    order = _order(buyer, address)
    part = order["seller_orders"][0]["id"].replace("-", "")
    shop = bazaar.a_id.replace("-", "")
    # What waits comes first, with a button to each.
    first = tg.webhook(tg._envelope(OWNER_TG, text="/away"))
    assert f"o:{part}" in _buttons(first)
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{order['seller_orders'][0]['id']}/confirm").status_code == 200  # fmt: skip
    choose = tg.press(OWNER_TG, f"w:{shop}")
    days = [one.split(":")[2] for one in _buttons(choose)]
    assert days[0] == _day(1).replace("-", "")
    assert len(days) == 10
    gone = tg.press(OWNER_TG, f"w:{shop}:{days[3]}")
    assert _buttons(gone) == [f"w:{shop}:now"]
    assert _alpha(bazaar)["opening"]["back_on"] == _day(4)
    back = tg.press(OWNER_TG, f"w:{shop}:now")
    assert _buttons(back) == ["checkin"]
    assert _alpha(bazaar)["takes_orders"] is True
    # Somebody else's shop is not theirs.
    other = bazaar.b_id.replace("-", "")
    tg.press(OWNER_TG, f"w:{other}:{days[3]}")
    db.rollback()
    assert db.scalar(select(Seller.away_since).where(Seller.id == bazaar.b_id)) is None


# -- 5: days of rest --------------------------------------------------------------------------------


def test_a_day_of_rest_for_everybody(bazaar: Bazaar, db: DbSession) -> None:
    for shop, shop_id in ((bazaar.a, bazaar.a_id), (bazaar.b, bazaar.b_id)):
        _say(shop, shop_id, [ALL_DAY] * 7)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    _order(buyer, address)
    names = {"name_en": "Christmas", "name_am": "ገና"}
    path = f"/admin/rest-days/{_day(0)}"
    assert ApiClient().put(path, json=names).status_code == 401
    assert bazaar.a.put(path, json=names).status_code in (401, 403)
    past = bazaar.staff.put(f"/admin/rest-days/{_day(-1)}", json=names)
    assert error_code(past) == "rest_day_is_over"
    made = bazaar.staff.put(path, json=names)
    assert made.json() == [{"day": _day(0), **names}]
    # What waited already gets the longer time.
    db.rollback()
    part = db.scalars(select(SellerOrder)).one()
    # To the second: some thousandths of one lie between the moment that the order has and the
    # one from which its time runs, which shows less than half an hour before midnight.
    later = part.response_deadline - (_midnight(1) + timedelta(hours=2))
    assert abs(later) < timedelta(seconds=1)
    said = _alpha(bazaar)["opening"]
    assert (said["state"], said["rest_day_am"], said["rest_day_en"]) == (
        "closed",
        "ገና",
        "Christmas",
    )
    # A shop says that it is open all the same.
    page = bazaar.a.put(f"/seller/{bazaar.a_id}/rest-days/{_day(0)}", json={"is_open": True}).json()
    assert page["rest_days"] == [{"day": _day(0), **names, "is_open": True}]
    offers_now = {one["store_slug"]: one["opening"]["state"] for one in _offers(bazaar)}
    assert offers_now == {"alpha": "open", "beta": "closed"}
    missing = bazaar.a.put(f"/seller/{bazaar.a_id}/rest-days/{_day(5)}", json={"is_open": True})
    assert error_code(missing) == "rest_day_not_found"
    # Entered by mistake: taken back.
    gone = bazaar.staff.put(path, json={**names, "is_active": False})
    assert gone.json() == []
    assert _offers(bazaar)[0]["opening"]["state"] == "open"


# -- 6: orders that pass without an answer ----------------------------------------------------------


def _pass(bazaar: Bazaar, db: DbSession, times: int, days_ago: int = 0) -> None:
    """So many orders pass without an answer; they were due at noon so many days ago, or today."""
    due = _midnight(-days_ago) + timedelta(hours=12) if days_ago else _midnight(0)
    for _ in range(times):
        buyer, address = bazaar.buyer()
        add_to_cart(buyer, bazaar.a128["id"])
        _order(buyer, address)
        db.execute(
            update(SellerOrder).where(SellerOrder.status == "placed").values(response_deadline=due)
        )
        db.commit()
        orders.expire_unanswered_orders(db)
        db.commit()
        opening.send_away(db, datetime.now(UTC))
        db.commit()


@pytest.mark.usefixtures("email_on")
def test_three_in_a_row_without_an_answer(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    _set(db, A_PHONE, "shop@example.com")
    _say(bazaar.a, bazaar.a_id, _week())
    # However many were due on one day: the shop still takes orders (D-184).
    _pass(bazaar, db, 4, days_ago=1)
    assert _alpha(bazaar)["takes_orders"] is True
    # An answer in between begins the count anew.
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    part = _order(buyer, address)["seller_orders"][0]["id"]
    declined = bazaar.a.post(
        f"/seller/{bazaar.a_id}/orders/{part}/decline", json={"reason": "Gone"}
    )
    assert declined.status_code == 200
    _pass(bazaar, db, 1, days_ago=1)
    _pass(bazaar, db, 1)
    assert _alpha(bazaar)["takes_orders"] is True
    _pass(bazaar, db, 1)
    offer = _alpha(bazaar)
    assert (offer["takes_orders"], offer["opening"]["back_on"]) == (False, None)
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()
    assert (page["away_by"], page["back_on"]) == ("markx", None)
    assert stock(db, bazaar.a128["id"])[1] == 0
    # It is told why, and how it comes back; once, here by email.
    run_once(datetime.now(UTC), outbox_limit=None)
    run_once(datetime.now(UTC), outbox_limit=None)
    (mail,) = [one for one in mail_server.taken if "is away" in str(one.message["Subject"])]
    assert f"/en/seller/{bazaar.a_id}/hours" in mail.part("html")
    assert "last 3 orders" in mail.part("plain")
    # Staff see whom to call, and why.
    (shop,) = bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"]
    assert (shop["store_name"], shop["away_since"] is not None) == ("Alpha", True)
    today = {one["key"]: one["count"] for one in bazaar.staff.get("/admin/today").json()["waiting"]}
    assert today["shops_to_call"] == 1
    # One press, and it has three again.
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/back").status_code == 200
    assert bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"] == []
    _pass(bazaar, db, 1, days_ago=1)
    _pass(bazaar, db, 1)
    assert _alpha(bazaar)["takes_orders"] is True
    # The founder can switch it off.
    settings_store.set_setting(db, "sellers.away_after_unanswered", 0)
    db.commit()
    _pass(bazaar, db, 1, days_ago=1)
    _pass(bazaar, db, 2)
    assert _alpha(bazaar)["takes_orders"] is True


def test_the_telegram_message_brings_it_back(bazaar: Bazaar, db: DbSession) -> None:
    _set(db, A_PHONE, telegram_id=OWNER_TG)
    _say(bazaar.a, bazaar.a_id, _week())
    _pass(bazaar, db, 2, days_ago=1)
    _pass(bazaar, db, 1)
    run_once(datetime.now(UTC), outbox_limit=None)
    (said,) = [m for m in read_dev_push_outbox() if m["template"] == "seller.away_unanswered"]
    assert said["telegram_id"] == OWNER_TG
    shop = bazaar.a_id.replace("-", "")
    assert said["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == f"w:{shop}:now"
    tg.press(OWNER_TG, f"w:{shop}:now")
    assert _alpha(bazaar)["takes_orders"] is True
    assert db.execute(text("select count(*) from sellers where away_since is not null")).scalar() == 0  # fmt: skip


# -- what the review of D-171 found -----------------------------------------------------------------


def test_a_day_of_rest_gives_back_only_what_it_takes(bazaar: Bazaar, db: DbSession) -> None:
    """Whoever waits at a shop that MarkX has as away, or that has changed its hours since, keeps
    the time that they were told; only a day of rest within that time makes it longer."""
    for shop, shop_id in ((bazaar.a, bazaar.a_id), (bazaar.b, bazaar.b_id)):
        _say(shop, shop_id, [ALL_DAY] * 7)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    _order(buyer, address)
    db.rollback()
    told = db.scalars(select(SellerOrder.response_deadline)).one()
    db.execute(update(Seller).values(away_since=datetime.now(UTC), away_by="markx"))
    db.commit()
    _say(bazaar.a, bazaar.a_id, _week(*range(6)))
    names = {"name_en": "Christmas", "name_am": "ገና"}
    assert bazaar.staff.put(f"/admin/rest-days/{_day(10)}", json=names).status_code == 200
    db.rollback()
    assert db.scalars(select(SellerOrder.response_deadline)).one() == told
    _say(bazaar.a, bazaar.a_id, [ALL_DAY] * 7)
    for _ in range(2):  # corrected, it is still the same day
        assert bazaar.staff.put(f"/admin/rest-days/{_day(0)}", json=names).status_code == 200
        db.rollback()
        longer = db.scalars(select(SellerOrder.response_deadline)).one()
        assert abs(longer - _midnight(1) - timedelta(hours=2)) < timedelta(seconds=1)


def test_goods_stay_when_their_shop_comes_back_with_old_prices(
    bazaar: Bazaar, db: DbSession
) -> None:
    limit = settings_store.get_int(db, "offers.stale_after_days")
    noon = _by_day()
    db.execute(update(Offer).values(price_confirmed_at=noon - timedelta(days=limit + 4)))
    db.commit()
    # Warned before it went away, and by the clock over for days.
    reminders.send_price_reminders(db, noon - timedelta(days=6))
    db.execute(
        update(Seller)
        .where(Seller.id == bazaar.a_id)
        .values(away_since=noon - timedelta(days=5), back_on=_today(), away_by="shop")
    )
    assert opening.refresh(db, noon) == 1
    db.commit()

    def there() -> set[str]:
        db.expire_all()
        return set(db.scalars(select(Offer.status).where(Offer.seller_id == bazaar.a_id)))

    offers.mark_stale_offers(db, now=noon + timedelta(minutes=1))
    db.commit()
    assert there() == {"active"}
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()["came_back"] is True
    # It is told anew, and has the rest of the day; then the old rule holds again.
    assert reminders.send_price_reminders(db, noon + timedelta(minutes=2)) >= 1
    offers.mark_stale_offers(db, now=noon + timedelta(hours=2))
    db.commit()
    assert there() == {"active"}
    offers.mark_stale_offers(db, now=noon + timedelta(days=1))
    db.commit()
    assert there() == {"stale"}
    # One press still brings all of it back.
    assert bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()["came_back"] is True


@pytest.mark.parametrize("comes_back", [False, True])
def test_the_return_of_one_shop_changes_nothing_for_another(
    bazaar: Bazaar, db: DbSession, comes_back: bool
) -> None:
    """Beta was never away: it is warned as ever, and its goods go off sale on their day, however
    often Alpha comes back."""
    limit = settings_store.get_int(db, "offers.stale_after_days")
    noon = _by_day()
    db.execute(update(Offer).values(price_confirmed_at=noon - timedelta(days=limit - 2)))
    db.commit()
    told, left = [], None
    for ahead in range(5):
        now = noon + timedelta(days=ahead)
        if comes_back:
            alpha = update(Seller).where(Seller.id == bazaar.a_id)
            db.execute(alpha.values(returned_at=now - timedelta(hours=1)))
        offers.mark_stale_offers(db, now=now)
        reminders.send_price_reminders(db, now)
        db.commit()
        db.expire_all()
        of_beta = select(PriceReminder.id).where(
            PriceReminder.seller_id == bazaar.b_id, PriceReminder.day == reminders.today(now)
        )
        told.append(db.scalar(of_beta) is not None)
        gone = db.scalar(select(Offer.status).where(Offer.id == bazaar.b128["id"])) == "stale"
        left = ahead if gone and left is None else left
    assert (told, left) == ([True, True, False, True, False], 3)


def test_a_shop_that_takes_no_orders_for_its_bill_is_not_told_that_it_does(
    bazaar: Bazaar, db: DbSession
) -> None:
    db.execute(
        update(Seller)
        .where(Seller.id == bazaar.a_id)
        .values(
            away_since=_by_day() - timedelta(days=5), back_on=_today(), away_by="shop",
            bill_paused_at=_by_day(),
        )
    )  # fmt: skip
    assert opening.refresh(db, _by_day()) == 1
    assert db.scalar(select(Notification.id).where(Notification.template == "seller.back_open")) is None  # fmt: skip


def test_every_list_puts_it_behind_and_no_choice_hides_it(bazaar: Bazaar, db: DbSession) -> None:
    assert bazaar.b.post(f"/seller/{bazaar.b_id}/offers/{bazaar.b128['id']}/pause").status_code == 200  # fmt: skip
    assert _away(bazaar, 5).status_code == 200
    outbox.drain(limit=None)
    for choice in ({}, {"condition": "new"}, {"min_level": 1}, {"max_price": 5_000_000, "min_level": 1}):  # fmt: skip
        found = ApiClient().get("/search", params={"q": "samsung", **choice}).json()
        (card,), (facts,) = found["results"], found["on_cards"]
        assert (card["in_stock"], card["min_price_santim"]) == (False, 1_850_000), choice
        assert (facts["takes_orders"], facts["price_santim"]) == (False, 1_850_000), choice
    # A second one that can be ordered stands before it, however often the first was sold.
    second = make_product(bazaar.staff, bazaar.catalog, name_en="Galaxy Beside", model="SM-X1", variants=[{"attribute_values": {"storage": "128gb", "colour": "black"}}])  # fmt: skip
    make_offer(bazaar.b, bazaar.b_id, second["variants"][0]["id"], price_santim=9_000_000)
    outbox.drain(limit=None)
    db.execute(
        update(SearchDocument)
        .where(SearchDocument.product_id == bazaar.product["id"])
        .values(popularity=50, freshest_price_at=datetime.now(UTC) + timedelta(hours=1))
    )
    db.commit()
    for order in ({}, {"sort": "freshness"}, {"sort": "price"}, {"sort": "newest"}):
        found = ApiClient().get("/search", params=order).json()["results"]
        assert [one["slug"] for one in found] == [second["slug"], bazaar.product["slug"]], order
