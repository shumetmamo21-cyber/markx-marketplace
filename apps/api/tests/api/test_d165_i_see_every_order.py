"""D-165: the list of orders on the staff's orders desk, what needs somebody, and the news of every
order for the super administrator. Every test here fails on the code before D-165."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.admin import goals
from markx.core import settings_store
from markx.core.brand import BRAND
from markx.core.db import session_scope
from markx.notifications import delivery, staff_texts, texts
from markx.notifications.models import Notification
from markx.notifications.push import PushErrorCode, read_dev_push_outbox
from markx.ops import staff_events, staff_news, waiting
from markx.ops.models import StaffEvent, StaffEventKind, StaffNotice, StaffNoticeKind
from markx.orders import desk, service
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import SellerOrder
from markx.telegram_bot import keyboards
from markx.worker.jobs import JOBS
from markx.worker.runner import run_once
from tests.api.test_d108_guest_checkout import _guest_order
from tests.api.test_d145_what_the_last_night_left import _telegram_answers
from tests.api.test_d146_markx_tells_its_staff import _on_telegram
from tests.api.test_fulfilment import _part, _two_seller_order
from tests.bazaar import ADMIN, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, staff_client

SUPER, OPS = 9001, 9002
# A Monday in Addis Ababa.
MONDAY = datetime(2027, 3, 1, tzinfo=ADDIS_ABABA)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db, stock=60)


def _order(bazaar: Bazaar, offer: str = "a256", quantity: int = 1) -> dict[str, Any]:
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, getattr(bazaar, offer)["id"], quantity)
    placed = checkout(buyer, address_id, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    return {**placed.json(), "buyer": buyer, "part": placed.json()["seller_orders"][0]["id"]}


def _shop(bazaar: Bazaar, order: dict[str, Any], *steps: str) -> None:
    base = f"/seller/{bazaar.a_id}/orders/{order['part']}"
    for step in steps:
        body: dict[str, Any] = {}
        if step == "handover":
            mine = order["buyer"].get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
            body = {"code": mine["handover_code"]}
        elif step == "payment":
            body = {"method": "cash"}
        elif step in ("decline", "delivery-failed", "return"):
            body = {"reason": "Demo reason"}
        answer = bazaar.a.post(f"{base}/{step}", json=body)
        assert answer.status_code == 200, (step, answer.text)


def _list(who: ApiClient, **params: Any) -> dict[str, Any]:
    answer = who.get("/admin/orders", params=params)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def _as_it_stands(db: DbSession, order: dict[str, Any], **values: Any) -> None:
    db.execute(update(SellerOrder).where(SellerOrder.id == order["part"]).values(**values))
    db.commit()


def _entered(db: DbSession, migrator: Any, order: dict[str, Any], ago: timedelta) -> None:
    """The part has stood where it stands for so long."""
    with migrator.begin() as owner:
        owner.execute(text("alter table order_status_events disable trigger user"))
        owner.execute(
            text(
                "update order_status_events set occurred_at = now() - :ago "
                "where seller_order_id = :part"
            ),
            {"ago": ago, "part": order["part"]},
        )
        owner.execute(text("alter table order_status_events enable trigger user"))


# -- the list ------------------------------------------------------------------------------------


def test_every_order_is_a_line_the_newest_first_and_says_nothing_about_the_buyer(
    bazaar: Bazaar, db: DbSession
) -> None:
    first = _order(bazaar, quantity=2)
    _, _, both = _two_seller_order(bazaar)
    _, placed = _guest_order(bazaar)
    found = _list(bazaar.staff, show="all")
    assert (found["need_somebody"], found["more"]) == (0, False)
    # One line for each shop's part.
    assert [(o["order_code"], o["store_name"], o["pieces"]) for o in found["orders"]] == [
        (placed["order_code"], "Alpha", 1), (both["code"], "Beta", 1), (both["code"], "Alpha", 2),
        (first["code"], "Alpha", 2),
    ]  # fmt: skip
    line = found["orders"][-1]
    assert line["total_santim"] == first["seller_orders"][0]["total_santim"]
    assert (line["status"], line["since"][:16]) == ("placed", line["placed_at"][:16])
    assert (line["reason"], line["shop_phone"]) == (None, bazaar_phone(bazaar))
    # Neither who the buyer is, nor how to reach them, nor where the goods go.
    whole = bazaar.staff.get("/admin/orders", params={"show": "all"}).text
    snapshot = first["address"]
    for key in ("recipient_name", "phone", "landmark", "area_name_en"):
        assert str(snapshot[key]) not in whole, key
    assert "Guest Buyer" not in whole
    # A page after the other.
    pages, before = [], None
    while True:
        page = _list(bazaar.staff, show="all", limit=1, **({"before": before} if before else {}))
        pages += [o["seller_order_id"] for o in page["orders"]]
        if not page["more"]:
            break
        before = pages[-1]
    assert pages == [o["seller_order_id"] for o in found["orders"]]


def bazaar_phone(bazaar: Bazaar) -> str:
    return str(bazaar.a.get(f"/seller/{bazaar.a_id}/legal").json()["contact_phone"])


def test_only_the_roles_that_open_the_page_read_the_list(bazaar: Bazaar, db: DbSession) -> None:
    for role, phone, allowed in (
        (StaffRole.OPERATIONS, "0911000301", True), (StaffRole.SUPPORT, "0911000302", True),
        (StaffRole.CATALOGUE, "0911000303", False), (StaffRole.FINANCE, "0911000304", True),
    ):  # fmt: skip
        answer = staff_client(db, phone, role).get("/admin/orders")
        assert (answer.status_code == 200) is allowed, role
    assert ApiClient().get("/admin/orders").status_code == 401
    assert error_code(bazaar.a.get("/admin/orders")) == "staff_only"


def test_on_its_way_is_what_a_rider_has_now(bazaar: Bazaar, db: DbSession) -> None:
    waits, road = _order(bazaar), _order(bazaar)
    _shop(bazaar, road, "confirm", "ready", "dispatch")
    found = _list(bazaar.staff, show="on_the_way")["orders"]
    assert [o["order_code"] for o in found] == [road["code"]]
    assert found[0]["status"] == "out_for_delivery"
    assert waits["code"] not in str(found)


def test_what_needs_somebody_stands_first_the_most_urgent_on_top(
    bazaar: Bazaar, db: DbSession, migrator_engine: Any
) -> None:
    day = timedelta(days=1)
    now = datetime.now(UTC)
    soon, sooner, failed, road, sent_not, unpaid, fresh = (_order(bazaar) for _ in range(7))
    _shop(bazaar, failed, "confirm", "ready", "dispatch", "delivery-failed")
    _shop(bazaar, road, "confirm", "ready", "dispatch")
    _shop(bazaar, sent_not, "confirm")
    _shop(bazaar, unpaid, "confirm", "ready", "dispatch", "handover")
    _shop(bazaar, fresh, "confirm", "ready")
    # Nothing but the failed delivery so far: everything else is as it should be.
    for one in (soon, sooner):
        _as_it_stands(db, one, response_deadline=now + timedelta(minutes=25))
    assert [(o["order_code"], o["reason"]) for o in _list(bazaar.staff)["orders"]] == [
        (failed["code"], "failed")
    ]
    _as_it_stands(db, soon, response_deadline=now + timedelta(minutes=9))
    _as_it_stands(db, sooner, response_deadline=now + timedelta(minutes=4))
    _entered(db, migrator_engine, road, 2 * day + timedelta(minutes=1))  # the limit of D-099
    _as_it_stands(db, sent_not, confirmed_at=now - day - timedelta(minutes=1))
    _as_it_stands(db, unpaid, delivered_at=now - day - timedelta(minutes=1))
    found = _list(bazaar.staff)
    assert found["need_somebody"] == 6
    assert [(o["order_code"], o["reason"]) for o in found["orders"]] == [
        (sooner["code"], "unanswered"), (soon["code"], "unanswered"), (failed["code"], "failed"),
        (road["code"], "on_the_road"), (sent_not["code"], "not_sent"), (unpaid["code"], "not_paid"),
    ]  # fmt: skip
    by_code = {o["order_code"]: o for o in found["orders"]}
    assert by_code[sooner["code"]]["answer_until"] is not None
    assert by_code[sent_not["code"]]["accepted_at"] is not None
    assert by_code[unpaid["code"]]["handed_over_at"] is not None
    # The same number on "Today" and in the morning's message, for each role that opens the page.
    db.rollback()
    for role, counts in (("super_admin", 6), ("finance", 6), ("catalogue", None)):
        lists = {w.key: w for w in waiting.what_waits(db, now, user_id=uuid.uuid4(), role=role)}
        assert (lists["orders"].count if counts else lists.get("orders")) == counts
    today = {w["key"]: w for w in bazaar.staff.get("/admin/today").json()["waiting"]}
    assert (today["orders"]["count"], today["orders"]["path"]) == (6, "orders")
    assert today["orders"]["since"] == (now - 2 * day).astimezone(ADDIS_ABABA).date().isoformat()

    # What was put right goes from the list.
    _shop(bazaar, unpaid, "payment")
    _shop(bazaar, sent_not, "ready", "dispatch")
    _shop(bazaar, sooner, "confirm")
    _shop(bazaar, failed, "return")
    assert [o["order_code"] for o in _list(bazaar.staff)["orders"]] == [soon["code"], road["code"]]
    # One whose time is over stands there until it has ended, also when the worker stands still.
    _as_it_stands(db, soon, response_deadline=now - timedelta(minutes=30))
    assert _list(bazaar.staff)["orders"][0]["order_code"] == soon["code"]
    with session_scope() as side:
        assert service.expire_unanswered_orders(side) == 1
    assert [o["order_code"] for o in _list(bazaar.staff)["orders"]] == [road["code"]]


def test_when_the_buyer_got_it_staff_decide_and_not_the_shop(bazaar: Bazaar, db: DbSession) -> None:
    """D-169: a line about a delivery that did not work says who has to act now."""
    order = _order(bazaar)
    _shop(bazaar, order, "confirm", "ready", "dispatch", "delivery-failed")
    desk = staff_client(db, "0911000300", StaffRole.OPERATIONS)
    (line,) = _list(desk)["orders"]
    assert (line["reason"], line["buyer_got_it"]) == ("failed", False)
    said = order["buyer"].post(
        f"/me/orders/{order['id']}/seller-orders/{order['part']}/received", json={"got_it": True}
    )
    assert said.status_code == 200, said.text
    (line,) = _list(desk)["orders"]
    assert (line["reason"], line["buyer_got_it"]) == ("failed", True)


@pytest.mark.parametrize(
    ("change", "stands"),
    [
        ({}, True),
        # Made to order: the shop named a day (D-114).
        ({"ready_by": "today"}, False),
        ({"ready_by": "yesterday"}, True),
        # A digital order is released by its payment; one to collect waits for its buyer.
        ({"mode": "digital"}, False),
        ({"mode": "shop_collection", "status": "ready"}, False),
        ({"mode": "shop_collection", "status": "confirmed"}, True),
    ],
)
def test_accepted_and_not_sent_for_a_day(
    bazaar: Bazaar, db: DbSession, migrator_engine: Any, change: dict[str, str], stands: bool
) -> None:
    order = _order(bazaar)
    _shop(bazaar, order, "confirm", "ready")
    today = datetime.now(ADDIS_ABABA).date()
    _as_it_stands(
        db, order, confirmed_at=datetime.now(UTC) - timedelta(hours=25),
        ready_by={"today": today, "yesterday": today - timedelta(days=1)}.get(
            change.get("ready_by", "")
        ),
    )  # fmt: skip
    if "status" in change or "mode" in change:
        with migrator_engine.begin() as owner:
            owner.execute(text("alter table seller_orders disable trigger user"))
            owner.execute(text("alter table shipments disable trigger user"))
            owner.execute(
                text("update seller_orders set status = :to where id = :part"),
                {"to": change.get("status", "ready"), "part": order["part"]},
            )
            owner.execute(
                text("update shipments set mode = :mode where seller_order_id = :part"),
                {"mode": change["mode"], "part": order["part"]},
            )
            owner.execute(text("alter table seller_orders enable trigger user"))
            owner.execute(text("alter table shipments enable trigger user"))
    assert bool(_list(bazaar.staff)["orders"]) is stands
    db.rollback()
    assert desk.how_many_need_somebody(db, datetime.now(UTC))[0] == int(stands)
    # The time is a setting.
    settings_store.set_setting(db, "orders.not_sent_after_hours", 26)
    db.commit()
    assert _list(bazaar.staff)["orders"] == []


def test_a_closed_shop_cannot_write_down_a_payment_any_more(bazaar: Bazaar, db: DbSession) -> None:
    order = _order(bazaar)
    _shop(bazaar, order, "confirm", "ready", "dispatch", "handover")
    _as_it_stands(db, order, delivered_at=datetime.now(UTC) - timedelta(days=2))
    assert _list(bazaar.staff)["need_somebody"] == 1
    db.execute(text("update sellers set status = 'closed' where id = :id"), {"id": bazaar.a_id})
    db.commit()
    assert _list(bazaar.staff)["need_somebody"] == 0


# -- the news of every order ---------------------------------------------------------------------


class Desk:
    """The founder's phone, with a clock of its own."""

    def __init__(self, db: DbSession, bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch) -> None:
        self.db, self.bazaar = db, bazaar
        self.now = MONDAY.replace(hour=10)
        for module in (staff_news, delivery):
            monkeypatch.setattr(module, "_now", lambda: self.now)
        staff_client(db, "0911000301", StaffRole.OPERATIONS)
        _on_telegram(db, ADMIN, SUPER)
        _on_telegram(db, "0911000301", OPS)

    def at(self, hour: int, minute: int = 0, day: int = 0) -> datetime:
        self.now = (MONDAY + timedelta(days=day)).replace(hour=hour, minute=minute)
        return self.now

    def happened(self, when: datetime | None = None) -> None:
        """What is not dated by this clock yet happened at that moment."""
        self.db.execute(
            update(StaffEvent)
            .where(StaffEvent.created_at < MONDAY - timedelta(days=9))
            .values(created_at=when or self.now)
        )
        self.db.commit()

    def work(self) -> None:
        with session_scope() as db:
            staff_news.tell_of_orders(db, self.now)
        assert run_once(self.now, jobs=(), outbox_limit=None).outbox.failed == 0

    def read(self, language: str = "en", chat: int = SUPER) -> list[str]:
        """Each message about orders without its first line."""
        return [
            texts.render_telegram(m["template"], m["params"], language).split("\n", 1)[1]
            for m in read_dev_push_outbox()
            if m["telegram_id"] == chat
            and m["template"] in (staff_texts.ORDER, staff_texts.ORDERS_AT_NIGHT)
        ]


@pytest.fixture
def founder(db: DbSession, bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch) -> Desk:
    return Desk(db, bazaar, monkeypatch)


def test_each_thing_that_happens_with_an_order_is_a_message_of_its_own_at_once(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    one, two, three = _order(bazaar), _order(bazaar), _order(bazaar)
    _shop(bazaar, two, "decline")
    _shop(bazaar, one, "confirm", "ready", "dispatch", "delivery-failed")
    founder.happened()
    founder.work()
    a, b, c = one["code"], two["code"], three["code"]
    assert founder.read() == [
        f"• A new order: {a}, from Alpha", f"• A new order: {b}, from Alpha",
        f"• A new order: {c}, from Alpha", f"• Alpha said no to order {b}",
        f"• The delivery of order {a} from Alpha did not work",
    ]  # fmt: skip
    # The next one a minute later: no hour lies between them.
    _shop(bazaar, one, "dispatch", "handover", "payment")
    founder.at(10, 1)
    founder.happened()
    founder.work()
    assert founder.read()[5:] == [f"• Order {a} from Alpha was handed over and paid: 1 of 50"]
    founder.work()  # nothing twice
    assert len(founder.read()) == 6
    # Nobody but the super administrator, and each has a button to its order.
    assert founder.read(chat=OPS) == []
    sent = [m for m in read_dev_push_outbox() if m["template"] == staff_texts.ORDER]
    (row,) = sent[0]["reply_markup"]["inline_keyboard"]
    assert row[0]["url"].endswith(f"/en/admin/orders?code={a}")
    assert a in row[0]["text"]
    for message in founder.read("am"):
        assert "Alpha" in message
        assert "{" not in message


def test_a_shop_that_does_not_answer_is_told_ten_minutes_before_and_when_it_is_over(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    silent, answers = _order(bazaar), _order(bazaar)
    founder.happened()
    founder.work()
    before = len(founder.read())
    for one in (silent, answers):
        _as_it_stands(db, one, response_deadline=founder.now + timedelta(minutes=9, seconds=30))
    with session_scope() as side:
        assert service.remind_approaching_deadline(side, now=founder.now) == 2
    # One of them answers before the message goes out: that is no news any more.
    db.execute(
        update(SellerOrder)
        .where(SellerOrder.id == answers["part"])
        .values(response_deadline=datetime.now(UTC) + timedelta(minutes=5))
    )
    db.commit()
    _shop(bazaar, answers, "confirm")
    founder.happened()
    founder.work()
    assert founder.read()[before:] == [
        f"• Alpha has not answered order {silent['code']}. Minutes left: 9"
    ]
    founder.at(10, 20)
    with session_scope() as side:
        assert service.expire_unanswered_orders(side, now=founder.now) == 1
    founder.happened()
    founder.work()
    assert founder.read()[before + 1 :] == [
        f"• Alpha let the time for order {silent['code']} pass. What was ordered from it has ended"
    ]


def test_an_order_from_two_shops_is_one_order(founder: Desk, bazaar: Bazaar, db: DbSession) -> None:
    buyer, _, order = _two_seller_order(bazaar)
    for shop, base in ((bazaar.a, bazaar.a_id), (bazaar.b, bazaar.b_id)):
        name = "alpha" if shop is bazaar.a else "beta"
        part = {"part": _part(order, name)["id"], "id": order["id"]}
        path = f"/seller/{base}/orders/{part['part']}"
        for step in ("confirm", "ready", *(["dispatch"] if name == "alpha" else [])):
            assert shop.post(f"{path}/{step}", json={}).status_code == 200
        mine = _part(buyer.get(f"/me/orders/{order['id']}").json(), name)
        code = {"code": mine["handover_code"]}
        assert shop.post(f"{path}/handover", json=code).status_code == 200
        assert shop.post(f"{path}/payment", json={"method": "cash"}).status_code == 200
    founder.happened()
    founder.work()
    code = order["code"]
    assert founder.read() == [
        f"• A new order: {code}, from Alpha, Beta",
        f"• Order {code} from Alpha was handed over and paid: 1 of 50",
    ]


def test_at_night_nothing_goes_out_and_eight_o_clock_has_it_in_one_message(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    night = _order(bazaar)
    founder.at(20, 0)
    founder.happened()
    founder.work()
    late = _order(bazaar)
    _shop(bazaar, late, "decline")
    founder.at(7, 59, day=1)
    founder.happened(founder.at(2, 0, day=1))
    founder.at(7, 59, day=1)
    founder.work()
    assert founder.read() == []
    founder.at(8, 0, day=1)
    founder.work()
    (message,) = founder.read()
    assert message.split("\n") == [
        f"• A new order: {night['code']}, from Alpha", f"• A new order: {late['code']}, from Alpha",
        f"• Alpha said no to order {late['code']}",
    ]  # fmt: skip
    (sent,) = [m for m in read_dev_push_outbox() if m["template"] == staff_texts.ORDERS_AT_NIGHT]
    urls = [row[0]["url"] for row in sent["reply_markup"]["inline_keyboard"]]
    assert [url.split("/admin/")[1] for url in urls] == [
        f"orders?code={night['code']}", f"orders?code={late['code']}", "orders?show=all",
    ]  # fmt: skip
    founder.at(8, 5, day=1)
    founder.work()
    founder.at(8, 0, day=2)
    founder.work()
    assert len(founder.read()) == 1, "nothing twice, and no message when nothing happened"


def test_what_an_outage_held_back_until_the_evening_comes_in_the_morning(
    founder: Desk, bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    order = _order(bazaar)
    founder.at(19, 50)
    founder.happened()
    with monkeypatch.context() as away:
        _telegram_answers(away, PushErrorCode.PROVIDER_UNAVAILABLE)
        with session_scope() as side:
            assert staff_news.tell_of_orders(side, founder.now) == 1
        run_once(founder.now, jobs=(), outbox_limit=None)
    founder.at(20, 30)
    run_once(founder.now, jobs=(), outbox_limit=None)
    assert founder.read() == []
    founder.at(8, 0, day=1)
    founder.work()
    assert founder.read() == [f"• A new order: {order['code']}, from Alpha"]
    founder.at(8, 0, day=2)
    founder.work()
    assert len(founder.read()) == 1
    assert db.scalar(select(func.count()).select_from(StaffNotice)) == 2


def _forty_nine(monkeypatch: pytest.MonkeyPatch, goal: int) -> None:
    monkeypatch.setattr(goals, "ORDERS_DELIVERED_AND_PAID", goal)


def test_after_the_goal_only_what_needs_somebody_is_told(
    founder: Desk, bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _forty_nine(monkeypatch, 2)
    done = [_order(bazaar) for _ in range(3)]
    for one in done[:2]:
        _shop(bazaar, one, "confirm", "ready", "dispatch", "handover", "payment")
    founder.happened()
    founder.work()
    assert founder.read()[-2:] == [
        f"• Order {done[0]['code']} from Alpha was handed over and paid: 1 of 2",
        f"• Order {done[1]['code']} from Alpha was handed over and paid: 2 of 2",
    ]
    before = len(founder.read())
    later = _order(bazaar)
    refused = _order(bazaar)
    _shop(bazaar, refused, "decline")
    _shop(bazaar, done[2], "confirm", "ready", "dispatch", "handover", "payment")
    _shop(bazaar, later, "confirm", "ready", "dispatch", "delivery-failed")
    founder.happened()
    founder.work()
    assert founder.read()[before:] == [
        f"• The delivery of order {later['code']} from Alpha did not work"
    ]


def test_a_number_is_told_once_and_the_goal_stays_reached(
    founder: Desk, bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An order that is counted may have a problem afterwards."""
    _forty_nine(monkeypatch, 3)

    def done() -> dict[str, Any]:
        one = _order(bazaar)
        _shop(bazaar, one, "confirm", "ready", "dispatch", "handover", "payment")
        return one

    def problem(one: dict[str, Any]) -> None:
        answer = one["buyer"].post(
            f"/me/orders/{one['id']}/seller-orders/{one['part']}/problem",
            json={"problem_type": "damaged", "description": "The box was open."},
        )
        assert answer.status_code == 200, answer.text

    def numbers() -> list[int]:
        db.rollback()
        found = db.scalars(select(StaffEvent.number).where(StaffEvent.number.is_not(None)))
        return sorted(n for n in found if n)

    done()
    problem(done())
    done()
    assert numbers() == [1, 2, 3], "after a problem the next one has the next number"
    problem(done())  # a fourth: not told, and with it fewer than the goal are left
    events = select(func.count()).select_from(StaffEvent).where(StaffEvent.kind == "order_came")
    before = db.scalar(events)
    done()
    db.rollback()
    assert (numbers(), db.scalar(events)) == ([1, 2, 3], before), "the goal stays reached"


def test_what_was_left_out_by_day_does_not_come_back_in_the_morning(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar)
    _shop(bazaar, order, "confirm", "ready", "dispatch", "delivery-failed")
    founder.happened()
    with session_scope() as side:
        assert staff_news.tell_of_orders(side, founder.now) == 2
    _shop(bazaar, order, "dispatch")  # it goes out again before the message does
    founder.work()
    assert founder.read() == [f"• A new order: {order['code']}, from Alpha"]
    _shop(bazaar, order, "delivery-failed")
    founder.at(19, 0)
    founder.happened()
    founder.work()
    in_markx = select(func.count()).select_from(Notification)
    in_markx = in_markx.where(Notification.template.like("staff.order%"))
    before = db.scalar(in_markx)
    for day in (1, 2):
        founder.at(8, 0, day=day)
        founder.work()
    db.rollback()
    assert len(founder.read()) == 2, "the second failure once, the first never"
    assert db.scalar(in_markx) == before, f"and nothing inside {BRAND} that says nothing"


def test_it_is_switched_off_and_on_in_settings(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    def switch(on: bool) -> None:
        answer = bazaar.staff.put("/admin/settings/staff.order_news", json={"value": on})
        assert answer.status_code == 200, answer.text

    first = _order(bazaar)
    founder.happened()
    with session_scope() as side:
        assert staff_news.tell_of_orders(side, founder.now) == 1
    switch(False)
    founder.work()  # switched off before it went out
    _order(bazaar)
    founder.happened()
    founder.work()
    assert founder.read() == []
    switch(True)
    founder.work()
    assert founder.read() == [], "what happened while it was off is not told afterwards"
    new = _order(bazaar)
    founder.happened()
    founder.work()
    assert founder.read() == [f"• A new order: {new['code']}, from Alpha"]
    assert first["code"] not in str(founder.read())
    # Nor the next morning, or the one after it.
    for day in (1, 2):
        founder.at(8, 0, day=day)
        founder.work()
    assert founder.read() == [f"• A new order: {new['code']}, from Alpha"]
    # Whoever is not super administrator changes nothing there.
    support = staff_client(db, "0911000302", StaffRole.SUPPORT)
    refused = support.put("/admin/settings/staff.order_news", json={"value": False})
    assert refused.status_code == 403


def test_an_order_with_an_open_problem_counts_when_staff_have_decided(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar)
    _shop(bazaar, order, "confirm", "ready", "dispatch", "handover")
    problem = {"problem_type": "damaged", "description": "The box was open."}
    base = f"/me/orders/{order['id']}/seller-orders/{order['part']}"
    assert order["buyer"].post(f"{base}/problem", json=problem).status_code == 200
    _shop(bazaar, order, "payment")
    kinds = lambda: list(db.scalars(select(StaffEvent.kind).order_by(StaffEvent.id)))  # noqa: E731
    db.rollback()
    assert StaffEventKind.ORDER_DONE not in kinds()
    decided = bazaar.staff.post(
        f"/admin/orders/seller-orders/{order['part']}/resolve-problem",
        json={"decision": "no_action", "reason": "The photos show it whole."},
    )
    assert decided.status_code == 200, decided.text
    db.rollback()
    assert kinds().count(StaffEventKind.ORDER_DONE) == 1


def test_two_orders_done_at_the_same_moment_have_two_numbers(bazaar: Bazaar, db: DbSession) -> None:
    orders = [_order(bazaar) for _ in range(4)]
    for one in orders:
        _shop(bazaar, one, "confirm", "ready", "dispatch", "handover")
    start = threading.Barrier(len(orders))
    answers: list[int] = []

    def pay(one: dict[str, Any]) -> None:
        shop = ApiClient()
        shop.http.cookies.update(bazaar.a.http.cookies)
        start.wait()
        path = f"/seller/{bazaar.a_id}/orders/{one['part']}/payment"
        answers.append(shop.post(path, json={"method": "cash"}).status_code)

    threads = [threading.Thread(target=pay, args=(one,)) for one in orders]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert answers == [200] * 4
    db.rollback()
    numbers = db.scalars(select(StaffEvent.number).where(StaffEvent.number.is_not(None)))
    assert sorted(n for n in numbers if n) == [1, 2, 3, 4]


def test_whoever_connects_telegram_later_hears_nothing_old(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    _order(bazaar)
    founder.happened()
    db.execute(
        text("update users set telegram_linked_at = :now where telegram_id = :id"),
        {"now": founder.now + timedelta(minutes=1), "id": SUPER},
    )
    db.commit()
    founder.at(10, 5)
    founder.work()
    assert founder.read() == []


def test_a_message_about_an_order_can_say_nothing_about_a_person(
    founder: Desk, bazaar: Bazaar, db: DbSession
) -> None:
    order = _order(bazaar)
    db.execute(
        text("update stores set name = :name where seller_id = :id"),
        {"name": "Al\u2028pha {code} {minutes}", "id": bazaar.a_id},
    )
    db.commit()
    founder.happened()
    founder.work()
    (said,) = founder.read()
    assert said == f"• A new order: {order['code']}, from Al pha {{code}} {{minutes}}"
    stored = " ".join(str(n) for n in db.scalars(select(Notification.params)))
    for word in (order["address"]["recipient_name"], order["address"]["phone"], "Alpha"):
        assert word not in said + stored.replace(order["code"], "")
    one = {"kind": "order_came", "code": order["code"], "names": ["A"]}
    for wrong in (
        {**one, "kind": "x"}, {**one, "code": "0911000000"}, {**one, "names": []},
        {**one, "names": ["a\nb"]}, {**one, "kind": "order_done"},
    ):  # fmt: skip
        with pytest.raises(staff_texts.Unsafe):
            staff_texts.order_line(wrong, "en")
    many = {"orders": [one] * (staff_texts.ORDERS_AT_MOST + 2)}
    lines = staff_texts.lines(staff_texts.ORDERS_AT_NIGHT, many, "en")
    assert lines[-1] == "And 2 more."
    buttons = keyboards.for_notification(staff_texts.ORDERS_AT_NIGHT, many, "am")
    assert buttons is not None
    assert len(buttons["inline_keyboard"]) == 2  # one order, and the list
    long = {"orders": [{**one, "names": ["ሀ" * 119] * 3}] * 20}
    assert len(staff_texts.render(staff_texts.ORDERS_AT_NIGHT, long, "en")) < 4_096
    assert staff_texts.lines(staff_texts.ORDERS_AT_NIGHT, long, "am")[-1].startswith("ሌሎች")
    five = staff_texts.order_line({**one, "names": list("ABCDE")}, "en")
    assert five.endswith("from A, B, C and 2 more")


def test_the_worker_does_it_every_minute_and_the_defaults_are_provisional() -> None:
    assert {job.name: job.every for job in JOBS}["staff.tell_of_orders"] == timedelta(minutes=1)
    for key, default in (
        ("staff.order_news", True), ("orders.not_sent_after_hours", 24),
        ("orders.not_paid_after_hours", 24),
    ):  # fmt: skip
        spec = settings_store.SETTINGS[key]
        assert (spec.default, "PROVISIONAL (P-165-" in spec.description) == (default, True)
    assert set(staff_news.ORDER_KINDS) == {k.value for k in staff_events.UNTIL_THE_GOAL} | {
        "order_unanswered", "order_failed",
    }  # fmt: skip
    assert {StaffNoticeKind.ORDER, StaffNoticeKind.ORDERS_AT_NIGHT} == {"order", "orders_at_night"}
