"""D-184: the clock, and who is told. Every test here fails on the code before D-184."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.core.brand import BRAND
from markx.notifications import order_email, texts
from markx.notifications.models import Notification, NotificationDelivery, Outbox
from markx.notifications.push import read_dev_push_outbox
from markx.offers.models import InventoryReservation
from markx.orders import desk, last_days, service
from markx.orders.models import OrderItem, SellerOrder, SellerOrderReminder
from markx.performance import service as performance
from markx.sellers import opening
from markx.sellers.hours import ADDIS_ABABA
from markx.sellers.models import Seller
from markx.worker import outbox
from tests import telegram_play as tg
from tests.api.test_d108_guest_checkout import _guest_order, _track
from tests.api.test_d166_news_reach_whoever_has_no_telegram import (
    SHOP,
    _by_email,
    _mails,
    _set,
    _work,
)
from tests.api.test_d171_open_closed_away import OWNER_TG, _alpha, _day, _say, _today
from tests.bazaar import A_PHONE, Bazaar, stock
from tests.clock import noon_in_a_week
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout
from tests.standins.smtp import SmtpStandIn

DAY = {"open": "08:30", "close": "18:00", "break_from": "12:30", "break_to": "13:30"}
NAMES = {"name_en": "Christmas", "name_am": "ገና"}


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


def at(ahead: int, clock: str) -> datetime:
    hour, minute = map(int, clock.split(":"))
    return datetime.combine(_today() + timedelta(days=ahead), time(hour, minute), ADDIS_ABABA)


def _order(bazaar: Bazaar, method: str = "seller_rider", buyer: Any = None) -> dict[str, Any]:
    client, address = buyer or bazaar.buyer()
    add_to_cart(client, bazaar.a128["id"])
    placed = checkout(client, address, {"alpha": method})
    assert placed.status_code == 201, placed.text
    order = dict(placed.json())
    return {**order, "buyer": client, "part": order["seller_orders"][0]["id"]}


def _shop(bazaar: Bazaar, part: str, *steps: str) -> None:
    for step in steps:
        done = bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/{step}", json={})
        assert done.status_code == 200, done.text


def _part(db: DbSession, part: str) -> SellerOrder:
    db.rollback()
    row = db.get(SellerOrder, part, populate_existing=True)
    assert row is not None
    return row


def _placed(db: DbSession, part: str, moment: datetime) -> SellerOrder:
    """As if it had been placed at that moment, by the shop's own hours."""
    row = _part(db, part)
    until = opening.hours_of(db, [row.seller_id])[row.seller_id].answer_until(
        moment, 30, 120, timedelta(days=3)
    )
    row.created_at, row.response_deadline = moment, until
    db.commit()
    return _part(db, part)


def _told(db: DbSession, *templates: str) -> list[tuple[str, dict[str, Any]]]:
    db.rollback()
    return [
        (one.template, one.params)
        for one in db.scalars(
            select(Notification).order_by(Notification.created_at, Notification.id)
        )
        if one.template in templates
    ]


def _run(db: DbSession, job: Any, now: datetime) -> int:
    db.rollback()
    done = int(job(db, now))
    db.commit()
    return done


# -- 1: the orders of the night ------------------------------------------------------------------------


def test_an_order_of_the_night_waits_until_two_hours_after_the_opening(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Placed for real at each of these moments: its shop, its buyer and its pieces have the same end."""
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    cases = (
        ("20:15", at(2, "10:30")),  # at night
        ("17:45", at(2, "10:30")),  # it closes before thirty minutes are over
        ("12:10", at(1, "15:30")),  # its break comes in between
        ("17:30", at(1, "18:00")),  # as long as every other order
        ("10:00", at(1, "10:30")),
    )
    for clock, until in cases:
        moment = at(1, clock).astimezone(UTC)
        monkeypatch.setattr(service, "_now", lambda moment=moment: moment)
        order = _order(bazaar)
        part = _part(db, order["part"])
        assert part.response_deadline == until, clock
        held = db.scalar(
            select(InventoryReservation.expires_at)
            .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
            .where(OrderItem.seller_order_id == part.id)
        )
        assert held == until
        for page in (
            order["buyer"].get(f"/me/orders/{order['id']}").json()["seller_orders"][0],
            bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part.id}").json(),
        ):
            assert datetime.fromisoformat(page["response_deadline"]) == until
        assert order["buyer"].post(
            f"/me/orders/{order['id']}/seller-orders/{part.id}/cancel", json={}
        ).status_code == 200  # fmt: skip


def test_one_message_when_the_shop_opens(bazaar: Bazaar, db: DbSession) -> None:
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    parts = [_order(bazaar)["part"] for _ in range(5)]
    for part, clock in zip(parts[:4], ("17:50", "20:00", "22:30", "23:59"), strict=True):
        _placed(db, part, at(0, clock))
    _placed(db, parts[4], at(1, "08:35"))  # it came when the shop was open
    waited = "seller.orders_waited"
    for clock in ("06:00", "08:29"):
        assert _run(db, opening.tell_what_waited, at(1, clock)) == 0
    assert _run(db, opening.tell_what_waited, at(1, "08:36")) == 1
    ((_, said),) = _told(db, waited)
    assert (said["count"], datetime.fromisoformat(said["until"])) == (4, at(1, "10:30"))
    assert said["shop_name"] == "Alpha"
    # Once: neither a minute later, nor after the break.
    for clock in ("08:37", "13:31"):
        _run(db, opening.tell_what_waited, at(1, clock))
    assert len(_told(db, waited)) == 1
    english = texts.render_telegram(waited, said, "en")
    assert "Shop: Alpha" in english
    assert "4 orders came while your shop was closed, or just before." in english
    assert "at 10:30" in english
    assert "መልስ ይስጡ" in texts.render_telegram(waited, said, "am")


def test_nobody_is_told_of_what_was_answered_before_the_opening(
    bazaar: Bazaar, db: DbSession
) -> None:
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    first, second = (_order(bazaar)["part"] for _ in range(2))
    for part in (first, second):
        _placed(db, part, at(0, "21:00"))
    _shop(bazaar, first, "confirm")
    assert _run(db, opening.tell_what_waited, at(1, "08:30")) == 1
    assert [said["count"] for _, said in _told(db, "seller.orders_waited")] == [1]


def _pass(bazaar: Bazaar, db: DbSession, due: datetime, times: int) -> None:
    for _ in range(times):
        part = _order(bazaar)["part"]
        db.rollback()
        db.execute(update(SellerOrder).where(SellerOrder.id == part).values(response_deadline=due))
        db.commit()
        _run(db, lambda db, now: service.expire_unanswered_orders(db, now=now), datetime.now(UTC))
        _run(db, opening.send_away, datetime.now(UTC))


def test_a_shop_is_away_only_after_orders_were_due_on_two_different_days(
    bazaar: Bazaar, db: DbSession
) -> None:
    _say(bazaar.a, bazaar.a_id, [{"open": "00:00", "close": "24:00"}] * 7)
    # Five orders of one night, all due on one morning.
    _pass(bazaar, db, at(-1, "10:30"), 5)
    assert _alpha(bazaar)["takes_orders"] is True
    # One more on the day after.
    _pass(bazaar, db, datetime.now(UTC) - timedelta(seconds=1), 1)
    assert _alpha(bazaar)["takes_orders"] is False


# -- 2: the last day -----------------------------------------------------------------------------------


def _accepted(
    bazaar: Bazaar, part: str, moment: datetime, *, ready: datetime | None = None
) -> None:
    """The shop accepted it at that moment, and packed it at the other."""
    with pytest.MonkeyPatch.context() as clock:
        for step, when in (("confirm", moment), ("ready", ready)):
            if when is not None:
                clock.setattr(service, "_now", lambda when=when: when.astimezone(UTC))
                _shop(bazaar, part, step)


def _pages(bazaar: Bazaar, order: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        order["buyer"].get(f"/me/orders/{order['id']}").json()["seller_orders"][0],
        bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{order['part']}").json(),
    ]


def test_both_sides_read_until_which_day_an_order_is_kept(bazaar: Bazaar, db: DbSession) -> None:
    order = _order(bazaar, "shop_collection")
    assert [page["last_day"] for page in _pages(bazaar, order)] == [None, None]
    _shop(bazaar, order["part"], "confirm")
    # Cancelled fourteen days after this moment: the day before is the last whole one.
    end = _day(13)
    assert [page["last_day"] for page in _pages(bazaar, order)] == [end, end]
    _shop(bazaar, order["part"], "ready")
    ((_, said),) = _told(db, "order.ready_for_collection")
    assert said["last_day"] == end
    for language, words in (("en", "It is kept for you until"), ("am", "ድረስ ይቀመጥልዎታል")):
        assert words in texts.render_telegram("order.ready_for_collection", said, language)
    # The day is right: on it the job leaves the order alone, whatever the hour.
    assert service.cancel_overdue_fulfilment(db, now=at(14, "00:00") - timedelta(seconds=1)) == 0
    assert service.cancel_overdue_fulfilment(db, now=at(15, "00:00")) == 1


def test_goods_that_wait_at_the_shop_are_spoken_of_in_time_and_once(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar, "shop_collection")
    # Today, whatever the hour of the test is.
    accepted, packed = at(0, "00:01"), at(0, "21:00")
    _accepted(bazaar, order["part"], accepted, ready=packed)
    waits, last, shop = last_days.PICK_UP_WAITS, last_days.PICK_UP_LAST, last_days.PICK_UP_LAST_FOR_SELLER  # fmt: skip
    job = service.remind_of_the_last_days
    assert _run(db, job, at(2, "19:50")) == 0
    # Two days after it was packed, and by day alone.
    assert _run(db, job, at(2, "21:30")) == 0
    assert _run(db, job, at(3, "08:00")) == 1
    assert _told(db, waits, last, shop) == [
        (waits, {
            "order_id": order["id"], "seller_order_id": order["part"],
            "order_code": order["code"], "last_day": _day(13),
        }),
    ]  # fmt: skip
    # Two days before the end both sides hear it.
    assert _run(db, job, at(10, "19:50")) == 0
    assert _run(db, job, at(11, "07:59")) == 0
    assert _run(db, job, at(11, "08:00")) == 1
    assert {template for template, _ in _told(db, last, shop)} == {last, shop}
    for ahead in (11, 12, 13):
        assert _run(db, job, at(ahead, "12:00")) == 0
    # It stands among those that need somebody once it has waited for three days.
    db.rollback()
    assert desk.how_many_need_somebody(db, at(3, "20:59"))[0] == 0
    assert desk.how_many_need_somebody(db, at(3, "21:01"))[0] == 1
    row = desk.orders(db, show="needs", before=None, limit=10, now=at(4, "12:00"))["orders"][0]
    assert (row["reason"], row["order_code"]) == ("not_picked_up", order["code"])


def test_an_order_packed_near_its_end_brings_one_reminder_and_not_two(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar, "shop_collection")
    _accepted(bazaar, order["part"], at(0, "00:01"), ready=at(9, "10:00"))
    for ahead in (11, 12, 13):
        _run(db, service.remind_of_the_last_days, at(ahead, "09:30"))
    assert [template for template, _ in _told(db, last_days.PICK_UP_WAITS)] == []
    assert len(_told(db, last_days.PICK_UP_LAST)) == 1


def test_an_order_that_a_shop_forgets(bazaar: Bazaar, db: DbSession) -> None:
    """Accepted, packed and not sent in the 24 hours that were promised."""
    order, in_time = _order(bazaar), _order(bazaar)
    _shop(bazaar, in_time["part"], "confirm", "ready")
    cancel = f"/me/orders/{order['id']}/seller-orders/{order['part']}/cancel"
    # While it is in time a packed one cannot be cancelled.
    refused = in_time["buyer"].post(
        f"/me/orders/{in_time['id']}/seller-orders/{in_time['part']}/cancel", json={}
    )
    assert error_code(refused) == "order_cannot_be_cancelled"
    before = _pages(bazaar, in_time)
    assert [page["is_late"] for page in before] == [False, False]
    yesterday = datetime.now(UTC) - timedelta(hours=25)
    _accepted(bazaar, order["part"], yesterday, ready=yesterday)
    pages = _pages(bazaar, order)
    assert [page["is_late"] for page in pages] == [True, True]
    assert pages[0]["can_cancel"] is True
    job = service.remind_of_the_last_days
    # At night nobody is written to; the other one is late then too.
    noon = at(2, "12:00")
    assert _run(db, job, at(2, "03:00")) == 0
    assert _run(db, job, noon) == 2
    assert _run(db, job, noon + timedelta(days=1)) == 0
    told = [
        template for template, said in _told(db, last_days.LATE, last_days.LATE_FOR_SELLER)
        if said["order_code"] == order["code"]
    ]  # fmt: skip
    assert sorted(told) == sorted([last_days.LATE, last_days.LATE_FOR_SELLER])
    assert order["buyer"].post(cancel, json={}).status_code == 200
    part = _part(db, order["part"])
    assert (part.status, part.closed_reason) == ("cancelled", "cancelled_late")
    assert stock(db, bazaar.a128["id"]) == (60, 1)  # the other one


def test_what_was_late_is_never_held_against_its_buyer(bazaar: Bazaar, db: DbSession) -> None:
    buyer = bazaar.buyer()
    for _ in range(3):
        order = _order(bazaar, buyer=buyer)
        long_ago = datetime.now(UTC) - timedelta(hours=25)
        _accepted(bazaar, order["part"], long_ago, ready=long_ago)
        path = f"/me/orders/{order['id']}/seller-orders/{order['part']}/cancel"
        assert buyer[0].post(path, json={"reason": "I changed my mind"}).status_code == 200
    _order(bazaar, buyer=buyer)


def test_a_guest_may_cancel_what_is_late(bazaar: Bazaar, db: DbSession) -> None:
    _, placed = _guest_order(bazaar)
    part = _track(placed["tracking_path"])["seller_orders"][0]["id"]
    # In time: only until the shop has answered (F-28).
    _, other = _guest_order(bazaar, ip="203.0.113.11", phone="0911555777")
    _shop(bazaar, _track(other["tracking_path"])["seller_orders"][0]["id"], "confirm")
    assert _track(other["tracking_path"])["seller_orders"][0]["can_cancel"] is False
    _accepted(bazaar, part, datetime.now(UTC) - timedelta(hours=25))
    page = _track(placed["tracking_path"])["seller_orders"][0]
    assert (page["is_late"], page["can_cancel"]) == (True, True)
    route, _, query = placed["tracking_path"].removeprefix("/api/v1").partition("?")
    gone = ApiClient().post(
        f"{route}/seller-orders/{part}/cancel",
        params=dict(one.split("=") for one in query.split("&")),
    )
    assert gone.status_code == 200, gone.text
    assert _part(db, part).closed_reason == "cancelled_late"


def test_the_days_on_which_the_shop_is_closed_do_not_make_it_late(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Accepted yesterday at noon; today is a day of rest for everybody."""
    order = _order(bazaar)
    _accepted(bazaar, order["part"], at(-1, "12:00"))
    assert bazaar.staff.put(f"/admin/rest-days/{_day(0)}", json=NAMES).status_code == 200
    db.rollback()
    part = _part(db, order["part"])
    assert last_days.late_ones(db, [part], at(1, "11:59")) == set()
    assert last_days.late_ones(db, [part], at(1, "12:01")) == {part.id}


def test_goods_made_to_order_are_late_after_the_day_that_the_shop_named(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar)
    _accepted(bazaar, order["part"], at(-6, "12:00"))
    part = _part(db, order["part"])
    db.expunge(part)
    part.ready_by = date.fromisoformat(_day(1))
    assert last_days.late_ones(db, [part], at(1, "23:59")) == set()
    assert last_days.late_ones(db, [part], at(2, "00:00")) == {part.id}
    # Packed: from the end of that day on it has the hours that a delivery takes here (P-184-7).
    part.status = "ready"
    assert last_days.late_ones(db, [part], at(2, "23:59")) == set()
    assert last_days.late_ones(db, [part], at(3, "00:00")) == {part.id}


# -- 3: a shop without Telegram --------------------------------------------------------------------------


@pytest.mark.usefixtures("email_on")
def test_a_shop_without_telegram_hears_the_end_of_an_order_by_email(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    _set(db, A_PHONE, SHOP)
    ran_out, forgotten = _order(bazaar), _order(bazaar, "shop_collection")
    _shop(bazaar, forgotten["part"], "confirm")
    _work()
    mail_server.taken.clear()
    _run(db, lambda db, now: service.cancel_overdue_fulfilment(db, now=now), at(15, "12:00"))
    db.execute(
        update(SellerOrder).where(SellerOrder.id == ran_out["part"])
        .values(response_deadline=datetime.now(UTC) - timedelta(minutes=1))
    )  # fmt: skip
    db.commit()
    _run(db, lambda db, now: service.expire_unanswered_orders(db, now=now), datetime.now(UTC))
    _work()
    assert sorted(_mails(mail_server, SHOP)) == sorted(
        [
            f"{BRAND}: Order {ran_out['code']} ended: it was not answered in time",
            f"{BRAND}: {BRAND} cancelled order {forgotten['code']}: it was not completed in time",
        ]
    )


@pytest.mark.usefixtures("email_on")
def test_the_new_messages_go_by_email_too(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    _set(db, A_PHONE, SHOP)
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    waits = _order(bazaar)
    _work()
    mail_server.taken.clear()
    _placed(db, waits["part"], at(0, "22:00"))
    assert bazaar.staff.put(f"/admin/rest-days/{_day(6)}", json=NAMES).status_code == 200
    _run(db, opening.tell_what_waited, at(1, "08:30"))
    _run(db, opening.tell_of_rest_days, at(1, "09:00"))
    _work()
    waited, rest = mail_server.taken
    assert (
        waited.message["Subject"]
        == f"{BRAND}: Orders came while your shop was closed: please answer"
    )
    assert "One order came while your shop was closed" in waited.part("plain")
    assert f"/en/seller/{bazaar.a_id}/orders" in waited.part("plain")
    assert "day of rest for everybody: Christmas" in rest.part("plain")
    assert f"/en/seller/{bazaar.a_id}/hours" in rest.part("plain")


@pytest.mark.usefixtures("email_on")
def test_the_figures_of_the_week_come_by_email_last_and_by_day(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    _set(db, A_PHONE, SHOP)
    _work()
    mail_server.taken.clear()
    _run(db, performance.send_weekly_reports, noon_in_a_week())

    def again() -> None:
        """The hours pass, and the worker comes to what waits."""
        db.rollback()
        db.execute(update(Outbox).where(Outbox.status == "pending").values(run_after=func.now()))
        db.commit()
        outbox.drain(limit=None)

    # At night it waits for the morning.
    night: list[datetime | None] = [datetime.now(UTC) + timedelta(hours=5)]
    monkeypatch.setattr(order_email, "next_morning", lambda now: night[0])
    _work()
    assert _mails(mail_server, SHOP) == []
    assert _by_email(db, "seller.weekly_report")[0][1:] == ("retrying", "night")
    # By day it waits while other news of orders take the room.
    night[0] = None
    room = [False]
    real = order_email.email.has_room
    monkeypatch.setattr(
        order_email.email, "has_room",
        lambda *args, week=False, **more: (room[0] or not week) and real(*args, week=week, **more),
    )  # fmt: skip
    again()
    assert _by_email(db, "seller.weekly_report")[0][1:] == ("retrying", "email_part_used")
    room[0] = True
    again()
    assert _mails(mail_server, SHOP) == [f"{BRAND}: Your shop's week on {BRAND}"]
    said = mail_server.taken[0].part("plain")
    assert "Shop: Alpha" in said
    assert "orders received" in said
    assert "/checkin" not in said


@pytest.mark.usefixtures("email_on")
def test_the_figures_that_found_no_room_are_no_fault_of_the_mail_server(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The next try would come on the morning after the three days: they stand on the page alone, and
    "Operations" does not say that the mail server did not take them."""
    _set(db, A_PHONE, SHOP)
    _work()
    mail_server.taken.clear()
    _run(db, performance.send_weekly_reports, noon_in_a_week())
    real = order_email.email.has_room
    monkeypatch.setattr(
        order_email.email, "has_room",
        lambda *args, week=False, **more: not week and real(*args, week=week, **more),
    )  # fmt: skip
    _work()
    assert _by_email(db, "seller.weekly_report")[0][1] == "retrying"
    db.execute(
        update(Notification)
        .where(Notification.template == "seller.weekly_report")
        .values(created_at=datetime.now(UTC) - timedelta(days=2, hours=18))
    )
    db.execute(update(Outbox).where(Outbox.status == "pending").values(run_after=func.now()))
    db.commit()
    soon = datetime.now(UTC) + timedelta(hours=1)
    monkeypatch.setattr(
        order_email, "next_morning", lambda now: None if now < soon else now + timedelta(hours=12)
    )
    _work()
    assert _by_email(db, "seller.weekly_report")[0][1:] == ("skipped", "email_part_used")
    assert _mails(mail_server, SHOP) == []
    assert order_email.news(db, datetime.now(UTC)).not_taken == 0


def test_the_week_has_the_smallest_part_of_the_emails(db: DbSession) -> None:
    from markx.notifications import email

    assert email.WEEK_UNTIL < email.QUESTIONS_UNTIL < email.OTHER_ORDER_NEWS_UNTIL < 1


# -- 4: a day of rest for everybody ------------------------------------------------------------------------


def test_every_shop_hears_once_of_a_day_of_rest_a_week_before(
    bazaar: Bazaar, db: DbSession
) -> None:
    _set(db, A_PHONE, telegram_id=OWNER_TG)
    for shop, shop_id in ((bazaar.a, bazaar.a_id), (bazaar.b, bazaar.b_id)):
        _say(shop, shop_id, [DAY] * 7)
    assert bazaar.staff.put(f"/admin/rest-days/{_day(8)}", json=NAMES).status_code == 200
    job, news = opening.tell_of_rest_days, "seller.rest_day"
    assert _run(db, job, at(0, "12:00")) == 0  # eight days are left
    for clock in ("07:59", "20:00"):
        assert _run(db, job, at(1, clock)) == 0
    assert _run(db, job, at(1, "08:00")) == 2
    for ahead in (1, 2, 8):
        assert _run(db, job, at(ahead, "11:00")) == 0
    told = _told(db, news)
    assert {one["seller_id"] for _, one in told} == {bazaar.a_id, bazaar.b_id}
    mine = next(one for _, one in told if one["seller_id"] == bazaar.a_id)
    assert (mine["day"], mine["name_en"], mine["shop_name"]) == (_day(8), "Christmas", "Alpha")
    assert "«ክፍት ነን»" in texts.render_telegram(news, mine, "am")
    # One press says that it is open; pressed again it stays.
    button = f"h:{bazaar.a_id.replace('-', '')}:{_day(8).replace('-', '')}"
    for _ in range(2):
        assert "Alpha" in str(tg.press(OWNER_TG, button))
    page = bazaar.a.get(f"/seller/{bazaar.a_id}/hours").json()
    assert page["rest_days"] == [{"day": _day(8), **NAMES, "is_open": True}]
    # Never for somebody else's shop.
    tg.press(OWNER_TG, f"h:{bazaar.b_id.replace('-', '')}:{_day(8).replace('-', '')}")
    assert bazaar.b.get(f"/seller/{bazaar.b_id}/hours").json()["rest_days"][0]["is_open"] is False


def test_whom_a_day_of_rest_changes_nothing_for_is_not_asked(bazaar: Bazaar, db: DbSession) -> None:
    rest = _today() + timedelta(days=3)
    # Alpha never opens on that day of the week; Beta says at once that it is open.
    _say(bazaar.a, bazaar.a_id, [None if day == rest.weekday() else DAY for day in range(7)])
    _say(bazaar.b, bazaar.b_id, [DAY] * 7)
    assert bazaar.staff.put(f"/admin/rest-days/{_day(3)}", json=NAMES).status_code == 200
    said = bazaar.b.put(f"/seller/{bazaar.b_id}/rest-days/{_day(3)}", json={"is_open": True})
    assert said.status_code == 200
    assert _run(db, opening.tell_of_rest_days, at(0, "12:00")) == 0
    # A shop that is away until after it is not asked, and one that is back before is.
    _say(bazaar.a, bazaar.a_id, [DAY] * 7)
    for back, asked in ((4, 0), (2, 1)):
        db.execute(
            update(Seller).where(Seller.id == bazaar.a_id)
            .values(away_since=at(0, "09:00"), back_on=at(back, "00:00").date(), away_by="shop")
        )  # fmt: skip
        db.commit()
        assert _run(db, opening.tell_of_rest_days, at(0, "12:00")) == asked


def test_a_day_of_rest_that_is_entered_late_is_told_at_once(bazaar: Bazaar, db: DbSession) -> None:
    for shop, shop_id in ((bazaar.a, bazaar.a_id), (bazaar.b, bazaar.b_id)):
        _say(shop, shop_id, [DAY] * 7)
    assert bazaar.staff.put(f"/admin/rest-days/{_day(1)}", json=NAMES).status_code == 200
    assert _run(db, opening.tell_of_rest_days, at(0, "12:00")) == 2
    # A shop that is no longer active hears nothing of the next one.
    db.execute(update(Seller).where(Seller.id == bazaar.b_id).values(status="suspended"))
    db.commit()
    assert bazaar.staff.put(f"/admin/rest-days/{_day(2)}", json=NAMES).status_code == 200
    assert _run(db, opening.tell_of_rest_days, at(0, "12:00")) == 1


# -- 5: no message twice, each with its shop ---------------------------------------------------------------


def test_a_part_of_an_order_from_two_shops_names_its_shop(bazaar: Bazaar, db: DbSession) -> None:
    buyer, address = bazaar.buyer()
    _set(db, "0" + str(buyer.get("/me").json()["phone"]).removeprefix("+251"), telegram_id=7184)
    add_to_cart(buyer, bazaar.a128["id"])
    add_to_cart(buyer, bazaar.b128["id"])
    placed = checkout(buyer, address, {"alpha": "seller_rider", "beta": "shop_collection"})
    assert placed.status_code == 201, placed.text
    parts = {one["store_slug"]: one["id"] for one in placed.json()["seller_orders"]}
    _accepted(bazaar, parts["alpha"], datetime.now(UTC) - timedelta(hours=25))
    outbox.drain(limit=None)
    _run(db, service.remind_of_the_last_days, at(1, "12:00"))
    outbox.drain(limit=None)
    (said,) = [m for m in read_dev_push_outbox() if m["template"] == last_days.LATE]
    words = texts.render_telegram(said["template"], said["params"], "en")
    assert "is late" in words
    assert "This is about the part of Alpha." in words


def test_a_reminder_goes_out_once_even_when_two_workers_come_by(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar)
    _shop(bazaar, order["part"], "confirm")
    part = _part(db, order["part"])
    kind = last_days.ReminderKind.NOT_SENT_IN_TIME
    assert last_days.claim(db, part, kind, datetime.now(UTC)) is True
    assert last_days.claim(db, part, kind, datetime.now(UTC)) is False
    db.commit()
    assert db.scalar(select(func.count()).select_from(SellerOrderReminder)) == 1
    assert db.scalar(select(func.count()).select_from(NotificationDelivery)) is not None
