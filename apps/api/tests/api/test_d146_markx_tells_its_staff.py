"""MarkX tells its staff what came in, and each morning what waits (D-146).

Every test here fails on the code before D-146.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import AccountRecoveryCode, StaffMember, StaffRole, User
from markx.audit.models import AuditLog
from markx.core.brand import BRAND, BRAND_AM
from markx.core.db import session_scope
from markx.notifications import delivery, staff_texts, texts
from markx.notifications.models import EmailRecord, Notification, NotificationDelivery, Outbox
from markx.notifications.push import PushErrorCode, PushSendError, read_dev_push_outbox
from markx.offers.models import Offer
from markx.ops import staff_news, waiting
from markx.ops.models import StaffEvent, StaffNotice
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import Order
from markx.sellers.models import Seller, SellerMember, Store
from markx.telegram_bot import keyboards
from markx.worker.jobs import JOBS
from markx.worker.outbox import EMAIL_TOPICS
from markx.worker.runner import run_once
from tests.api.test_d145_what_the_last_night_left import _telegram_answers
from tests.api.test_disputes import Delivered
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.factories import (
    accept_staff_link,
    approve_seller,
    make_catalog,
    make_staff_link,
    staff_client,
    start_application,
    submit_application,
)
from tests.standins.smtp import SmtpStandIn

# A Monday in Addis Ababa.
MONDAY = datetime(2027, 3, 1, tzinfo=ADDIS_ABABA)
CHAT = {"super": 9001, "ops": 9002, "support": 9003, "catalogue": 9004, "finance": 9005}


class Crash(BaseException):
    """The worker process dying: not an Exception, so nothing catches it."""


class Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = MONDAY.replace(hour=10)
        for module in (staff_news, delivery):
            monkeypatch.setattr(module, "_now", lambda: self.now)

    def at(self, hour: int, minute: int = 0, day: int = 0) -> datetime:
        self.now = (MONDAY + timedelta(days=day)).replace(hour=hour, minute=minute)
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


def _person(db: DbSession, phone: str) -> User:
    db.rollback()
    return db.scalars(select(User).where(User.phone == "+251" + phone[1:])).one()


def _on_telegram(db: DbSession, phone: str, telegram_id: int, language: str = "en") -> User:
    user = _person(db, phone)
    user.telegram_id = user.bound_telegram_id = telegram_id
    user.telegram_linked_at = datetime.now(UTC)
    user.language = language
    db.commit()
    return user


@pytest.fixture
def staff(db: DbSession) -> dict[str, Any]:
    """One of each role that matters here, each with Telegram."""
    people = {}
    for name, phone, role in (
        ("super", "0911000200", StaffRole.SUPER_ADMIN), ("ops", "0911000301", StaffRole.OPERATIONS),
        ("support", "0911000302", StaffRole.SUPPORT), ("finance", "0911000304", StaffRole.FINANCE),
        ("catalogue", "0911000303", StaffRole.CATALOGUE),
    ):  # fmt: skip
        people[name] = staff_client(db, phone, role)
        _on_telegram(db, phone, CHAT[name])
    make_catalog(people["super"])
    return people


def _applies(staff: dict[str, Any], phone: str, name: str) -> str:
    client, seller_id = start_application(
        staff["super"], phone, tin=f"00{phone[2:]}", trade_name=name
    )
    submit_application(client, seller_id)
    return seller_id


def _came_in(db: DbSession, when: datetime) -> None:
    """Whatever is not dated by this clock yet came in at that moment."""
    db.execute(
        update(StaffEvent).where(StaffEvent.created_at < MONDAY - timedelta(days=30))
        .values(created_at=when)
    )  # fmt: skip
    db.commit()


def _work(now: datetime) -> None:
    """A pass of the worker: the two jobs, and what they left."""
    with session_scope() as db:
        staff_news.tell_what_waits(db, now)
        staff_news.tell_at_once(db, now)
    report = run_once(now, jobs=(), outbox_limit=None).outbox
    assert report.failed == 0


def _morning(clock: Clock) -> None:
    """The day's message has gone out, or nothing waited."""
    _work(clock.at(8, 30))


def _said(who: str, language: str = "en") -> list[str]:
    return [
        texts.render_telegram(m["template"], m["params"], language)
        for m in read_dev_push_outbox()
        if m["telegram_id"] == CHAT[who] and m["template"].startswith("staff.")
        and m["template"] in staff_news.TEMPLATES
    ]  # fmt: skip


# == at once ===================================================================================


def test_a_shop_that_applies_or_comes_back_is_told_at_once_to_who_may_open_that_list(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _morning(clock)
    client, seller_id = start_application(staff["super"], "0911000011", trade_name="Selam Shoes")
    submit_application(client, seller_id)
    _came_in(db, clock.at(10))
    _work(clock.at(10, 1))
    line = "• A shop applied: Selam Shoes"
    assert _said("super")[-1] == _said("ops")[-1] == f"{BRAND}, for the staff:\n{line}"
    # Support, the catalogue and finance may not open the applications.
    assert not any(
        "Selam" in one for who in ("support", "catalogue", "finance") for one in _said(who)
    )
    # It comes back with what was missing.
    asked = staff["super"].post(
        f"/admin/sellers/{seller_id}/request-documents", json={"reason": "A sharper photo."}
    )
    assert asked.status_code == 200
    assert client.post(f"/seller/{seller_id}/submit").status_code == 200
    _came_in(db, clock.at(12))
    _work(clock.at(12, 1))
    assert _said("ops")[-1].endswith("• A shop came back with what was missing: Selam Shoes")
    assert _said("ops", "am")[-1] == (
        f"{BRAND_AM}፣ ለሰራተኞች፦\n• ሱቅ የጎደለውን አሟልቶ ተመልሷል፦ Selam Shoes"
    )  # fmt: skip
    # Later passes say nothing more.
    said = len(_said("ops"))
    _work(clock.at(15))
    assert len(_said("ops")) == said


def test_a_problem_and_a_buyer_who_asks_for_help_are_told_to_who_handles_cases(
    db: DbSession, clock: Clock
) -> None:
    from tests.api.test_d115_digital import Bought, _digital
    from tests.api.test_d132_paying_for_a_digital_item import (
        _ask_for_help,
        _long_ago,
        _not_received,
        _say_paid,
    )
    from tests.factories import say_where_buyers_pay

    bazaar = Bazaar(db)
    support = staff_client(db, "0911000302", StaffRole.SUPPORT)
    assert support is not None
    _on_telegram(db, "0911000302", CHAT["support"])
    staff_client(db, "0911000304", StaffRole.FINANCE)
    _on_telegram(db, "0911000304", CHAT["finance"])
    _morning(clock)
    delivered = Delivered(bazaar)
    assert delivered.report().status_code == 200
    # Shop and buyer settle it themselves, until one of them does not agree (D-176).
    assert not db.scalar(select(func.count()).select_from(StaffEvent).where(
        StaffEvent.kind == "problem_reported"))  # fmt: skip
    no = {"way": "none", "reason": "It is what the page says."}
    assert bazaar.a.post(f"{delivered.seller}/problem/answer", json=no).status_code == 200
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert _say_paid(bought).status_code == 200
    _long_ago(db, 100)
    assert _not_received(bought).status_code == 200
    assert _ask_for_help(bought, "Call me on 0911223344, I am Sara").status_code == 200
    # Sent again after a lost answer, it is one.
    assert _ask_for_help(bought, "Call me on 0911223344, I am Sara").status_code == 200
    _came_in(db, clock.at(10))
    _work(clock.at(10, 1))
    codes = [
        one.get(f"/me/orders/{order}").json()["code"]
        for one, order in ((delivered.buyer, delivered.order_id), (bought.buyer, bought.order_id))
    ]
    (said,) = [one for one in _said("support") if "for the staff" in one]
    assert said == (
        f"{BRAND}, for the staff:\n"
        f"• A problem with order {codes[0]} needs a decision\n"
        f"• The buyer of a digital product asks {BRAND} for help: order {codes[1]}"
    )
    assert _said("finance") == []
    # Decided, or no longer waiting, before the message went out: nothing is said of it.
    db.rollback()
    reader = _person(db, "0911000302").id
    notice = db.scalars(select(StaffNotice).where(StaffNotice.user_id == reader,
                                                  StaffNotice.kind == "at_once")).one()  # fmt: skip

    def still() -> list[tuple[str, bool]]:
        db.rollback()
        return [(n["kind"], n["own"]) for n in staff_news._news(db, notice.id, reader, "support")]

    help_, problem = ("digital_help", False), ("problem_reported", False)
    assert still() == [problem, help_]
    # An order that the reader placed is the reader's own (D-098).
    db.execute(update(Order).where(Order.id == uuid.UUID(bought.order_id))
               .values(buyer_user_id=reader))  # fmt: skip
    db.commit()
    assert still() == [problem, ("digital_help", True)]
    decided = support.post(
        f"{delivered.admin}/resolve-problem",
        json={"decision": "no_action", "reason": "The photos show what was sold."},
    )
    assert decided.status_code == 200, decided.text
    assert still() == [("digital_help", True)]
    key = bought.pay(digital_keys={bought.item_id: "AAAA-BBBB"})
    assert key.status_code == 200, key.text
    assert still() == []
    # A link to the list and nothing that decides.
    (sent,) = [
        m for m in read_dev_push_outbox()
        if m["telegram_id"] == CHAT["support"] and m["template"] == "staff.news"
    ]  # fmt: skip
    rows = keyboards.for_notification("staff.news", sent["params"], "en")
    assert rows == {
        "inline_keyboard": [[{"text": "Problems", "url": "http://testserver/en/admin/problems"}]]
    }


def test_many_at_once_are_one_message_and_at_most_one_an_hour(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _morning(clock)
    for n in range(3):
        _applies(staff, f"09110000{20 + n}", f"Shop {n}")
    _came_in(db, clock.at(10))
    _work(clock.at(10, 1))
    news = [one for one in _said("ops") if "for the staff" in one]
    assert len(news) == 1
    assert news[0].count("•") == 3
    _applies(staff, "0911000030", "Shop 3")
    _applies(staff, "0911000031", "Shop 4")
    _came_in(db, clock.at(10, 5))
    for minute in (6, 30, 59):
        _work(clock.at(10, minute))
    assert len([one for one in _said("ops") if "for the staff" in one]) == 1
    _work(clock.at(11, 2))
    news = [one for one in _said("ops") if "for the staff" in one]
    assert len(news) == 2
    assert [name in news[1] for name in ("Shop 2", "Shop 3", "Shop 4")] == [False, True, True]


def test_more_than_ten_are_a_number() -> None:
    news = [{"kind": "shop_applied", "name": f"Shop {n}"} for n in range(13)]
    said = staff_texts.render("staff.news", {"news": news}, "en")
    assert said.count("•") == 11
    assert said.endswith("• And 3 more.")


# == the morning ==============================================================================


def test_each_morning_what_waits_for_each_role_and_since_when(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    first, second = _applies(staff, "0911000021", "One"), _applies(staff, "0911000022", "Two")
    for seller_id, days in ((first, 3), (second, 1)):
        db.execute(
            update(Seller).where(Seller.id == uuid.UUID(seller_id))
            .values(submitted_at=MONDAY - timedelta(days=days))
        )  # fmt: skip
    asked = staff["super"].post("/product-requests", json={"query": "Loom", "note": None})
    assert asked.status_code == 201
    db.execute(text("update product_requests set created_at = :at"), {"at": MONDAY})
    db.commit()
    _came_in(db, MONDAY - timedelta(hours=2))
    _work(clock.at(8, 29))
    assert _said("super") == []
    _work(clock.at(8, 31))
    assert _said("super") == [
        f"{BRAND}: what waits for you\n"
        "• Seller applications: 2, the oldest since 26 Feb 2027\n"
        "• Asked for: 1, the oldest since 1 Mar 2027\n"
        "• New since the last message: 2"
    ]
    assert _said("ops") == _said("super")
    assert (
        _said("support")
        == _said("catalogue")
        == [f"{BRAND}: what waits for you\n• Asked for: 1, the oldest since 1 Mar 2027"]
    )
    assert _said("finance") == []  # nothing waits: no message
    # Once a day, and what stood there is not told a second time at once.
    for hour in (9, 12, 19):
        _work(clock.at(hour))
    assert len(_said("super")) == 1
    _work(clock.at(8, 30, day=1))
    assert len(_said("super")) == 2
    assert "New since" not in _said("super")[1]
    # The links: each list, then the staff area.
    sent = [m for m in read_dev_push_outbox() if m["template"] == "staff.waiting"]
    rows = keyboards.for_notification("staff.waiting", sent[0]["params"], "en")
    assert rows is not None
    assert [row[0]["url"].removeprefix("http://testserver/en/") for row in rows["inline_keyboard"]] == [
        "admin/sellers", "admin/asked-for", "admin",
    ]  # fmt: skip
    assert all(set(row[0]) == {"text", "url"} for row in rows["inline_keyboard"])


def test_at_night_nothing_goes_out_and_the_morning_has_it(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _applies(staff, "0911000021", "Night shop")
    _came_in(db, clock.at(20, 5))
    for hour, day in ((20, 0), (23, 0), (3, 1), (7, 1), (8, 1)):
        _work(clock.at(hour, 10 if hour != 8 else 5, day=day))
    assert _said("super") == []
    _work(clock.at(8, 30, day=1))
    (morning,) = _said("super")
    assert "Seller applications: 1" in morning
    assert "New since the last message: 1" in morning
    _work(clock.at(9, 0, day=1))
    assert len(_said("super")) == 1


def test_a_message_that_the_worker_comes_to_at_night_is_not_sent(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _applies(staff, "0911000021", "Late shop")
    _came_in(db, clock.at(19, 58))
    with session_scope() as side:
        assert staff_news.tell_at_once(side, clock.at(19, 59)) == 2
    run_once(clock.at(20, 1), jobs=(), outbox_limit=None)
    assert _said("super") == []
    _work(clock.at(8, 30, day=1))
    assert "Seller applications: 1" in _said("super")[0]


def test_whoever_becomes_staff_after_the_message_begins_tomorrow(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(8, 5))
    db.execute(update(StaffMember).values(created_at=MONDAY - timedelta(days=9)))
    ops = _person(db, "0911000301")
    db.execute(
        update(StaffMember).where(StaffMember.user_id == ops.id)
        .values(created_at=clock.at(9))
    )  # fmt: skip
    db.commit()
    _work(clock.at(9, 5))
    assert [len([m for m in _said(who) if "what waits" in m]) for who in ("super", "ops")] == [1, 0]
    _work(clock.at(8, 30, day=1))
    assert "Seller applications: 1" in _said("ops")[-1]


def test_a_message_of_another_day_is_not_sent(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(8, 10))
    with session_scope() as side:
        assert staff_news.tell_what_waits(side, clock.at(8, 30)) == 2
    # The worker stood still for a day: this morning's message goes out, yesterday's not.
    clock.at(8, 30, day=1)
    run_once(clock.now, jobs=(), outbox_limit=None)
    assert _said("super") == []
    _work(clock.now)
    assert len(_said("super")) == 1


def test_one_who_cannot_be_told_does_not_hold_back_the_others(
    db: DbSession, staff: dict[str, Any], clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    ops = _person(db, "0911000301").id
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(8, 10))
    with monkeypatch.context() as patch:
        counts = waiting.what_waits

        def fails(*args: Any, user_id: uuid.UUID, role: str) -> Any:
            if user_id == ops:
                raise RuntimeError("not this one")
            return counts(*args, user_id=user_id, role=role)

        patch.setattr(staff_news.waiting, "what_waits", fails)
        _work(clock.at(8, 30))

    def mornings() -> list[int]:
        return [len([m for m in _said(who) if "what waits" in m]) for who in ("super", "ops")]

    assert mornings() == [1, 0]
    for minute in (35, 40):  # and is told as soon as it goes again, once
        _work(clock.at(8, minute))
    assert mornings() == [1, 1]


# == Telegram does not answer =================================================================


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Telegram, which can be switched off: nothing is taken, and MarkX knows it."""
    from markx.worker import outbox

    real, state = outbox.get_push_sender, {"off": False, "asked": 0}

    class Off:
        provider = "stand-in"

        def send(self, **_: Any) -> None:
            state["asked"] += 1
            raise PushSendError(PushErrorCode.CONNECTION_FAILED)

    monkeypatch.setattr(outbox, "get_push_sender", lambda: Off() if state["off"] else real())
    return state


def _minutes(clock: Clock, hour: int, minute: int, count: int) -> None:
    clock.at(hour, minute)
    for _ in range(count):
        _work(clock.now)
        clock.now += timedelta(minutes=1)


def test_the_morning_message_outlives_an_outage_of_telegram(
    db: DbSession, staff: dict[str, Any], clock: Clock, telegram: dict[str, Any]
) -> None:
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(8, 10))
    telegram["off"] = True
    _minutes(clock, 8, 30, 45)
    # Tried at once, then ever more seldom: never a flood at a Telegram that is down.
    assert 2 * 6 < telegram["asked"] <= 2 * 12
    assert _said("super") == []
    telegram["off"] = False
    _minutes(clock, 9, 15, 30)
    assert (len(_said("super")), len(_said("ops"))) == (1, 1)
    db.rollback()
    ends = db.scalars(
        select(NotificationDelivery.status).where(NotificationDelivery.template == "staff.waiting")
    )
    assert set(ends) == {"accepted"}


def test_an_outage_until_the_evening_ends_with_the_day(
    db: DbSession, staff: dict[str, Any], clock: Clock, telegram: dict[str, Any]
) -> None:
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(19, 30))
    telegram["off"] = True
    _minutes(clock, 19, 31, 40)
    assert telegram["asked"] > 2 * 6
    telegram["off"] = False
    _work(clock.at(20, 45))
    assert _said("super") == []
    db.rollback()
    assert db.scalars(
        select(Outbox).where(Outbox.finished_at.is_(None), Outbox.topic == "notify.push")
    ).all() == []  # fmt: skip
    _work(clock.at(8, 30, day=1))
    assert "Seller applications: 1" in _said("super")[0]


def test_what_comes_in_during_an_outage_joins_the_message_that_waits(
    db: DbSession, staff: dict[str, Any], clock: Clock, telegram: dict[str, Any]
) -> None:
    _morning(clock)
    telegram["off"] = True
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(10))
    _minutes(clock, 10, 0, 30)
    _applies(staff, "0911000022", "Two")
    _came_in(db, clock.at(11, 5))
    _minutes(clock, 11, 5, 5)  # more than an hour after the first was written
    telegram["off"] = False
    _minutes(clock, 11, 10, 30)
    (news,) = _said("super")
    assert ("One" in news, "Two" in news) == (True, True)
    db.rollback()
    counts = [
        note.params["count"]
        for note in db.scalars(select(Notification).where(Notification.template == "staff.news"))
        if note.channel == "in_app"
    ]
    assert counts == [2, 2]
    # The hour begins when it went out, not when it was written.
    _applies(staff, "0911000023", "Three")
    _came_in(db, clock.at(11, 45))
    _minutes(clock, 11, 45, 20)
    assert len(_said("super")) == 1
    _work(clock.at(12, 45))
    assert "Three" in _said("super")[1]


def test_nothing_joins_a_message_that_is_on_its_way(
    db: DbSession, staff: dict[str, Any], clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _morning(clock)
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(10))
    with session_scope() as side:
        assert staff_news.tell_at_once(side, clock.now) == 2
    from markx.worker import outbox

    real = outbox.get_push_sender()
    assert real is not None
    joined: list[int] = []

    class Slow:
        provider = "stand-in"

        def send(self, **message: Any) -> Any:
            if not joined:  # another worker's pass, while Telegram has this message
                _applies(staff, "0911000022", "Two")
                _came_in(db, clock.now)
                with session_scope() as side:
                    joined.append(staff_news.tell_at_once(side, clock.now))
            return real.send(**message)

    with monkeypatch.context() as patch:
        patch.setattr(outbox, "get_push_sender", lambda: Slow())
        run_once(clock.now, jobs=(), outbox_limit=None)
    # The one whose message had not begun is told of both; the other an hour later.
    assert joined == [1]
    assert sorted("Two" in _said(who)[0] for who in ("super", "ops")) == [False, True]
    _work(clock.at(11, 1))
    told = [sum("Two" in one for one in _said(who)) for who in ("super", "ops")]
    assert told == [1, 1]


def test_what_comes_in_while_a_message_is_read_out_is_not_lost(
    db: DbSession, staff: dict[str, Any], clock: Clock, telegram: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    """Between "what is there to say" and "it is on its way", nothing may join it."""
    _morning(clock)
    telegram["off"] = True
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(10))
    _work(clock.now)
    telegram["off"] = False
    record, passes = delivery._record, []

    def and_another_worker(*args: Any, **values: Any) -> int:
        if values["status"] == "sending" and not passes:
            passes.append(1)
            _applies(staff, "0911000022", "Two")
            _came_in(db, clock.now)
            with session_scope() as side:
                staff_news.tell_at_once(side, clock.now)
        return record(*args, **values)

    monkeypatch.setattr(delivery, "_record", and_another_worker)
    for hour, minute in ((10, 5), (10, 20), (11, 25), (12, 30)):
        _work(clock.at(hour, minute))
    assert passes == [1]
    told = [sum("Two" in one for one in _said(who)) for who in ("super", "ops")]
    assert told == [1, 1]


# == nothing twice, nothing to somebody else ===================================================


def test_the_same_message_never_goes_out_twice_also_when_the_worker_stops(
    db: DbSession, staff: dict[str, Any], clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(10))
    # It stops while the messages are written: all of it or none.
    with monkeypatch.context() as patch:

        def dies(*_: Any, **__: Any) -> None:
            raise Crash

        patch.setattr(staff_news.notifications, "notify", dies)
        with pytest.raises(Crash), session_scope() as side:
            staff_news.tell_at_once(side, clock.now)
    db.rollback()
    assert db.scalars(select(StaffNotice)).all() == []

    # It stops while Telegram has the message.
    asked: list[int] = []

    class Dies:
        provider = "stand-in"

        def send(self, *, telegram_id: int, **_: Any) -> None:
            asked.append(telegram_id)
            raise Crash

    with session_scope() as side:
        assert staff_news.tell_at_once(side, clock.now) == 2
    with monkeypatch.context() as patch:
        patch.setattr("markx.worker.outbox.get_push_sender", lambda: Dies())
        with pytest.raises(Crash):
            run_once(clock.now, jobs=(), outbox_limit=None)
    assert len(asked) == 1
    for minutes in (5, 30):
        run_once(clock.now + timedelta(minutes=minutes), jobs=(), outbox_limit=None)
    sent = [m["telegram_id"] for m in read_dev_push_outbox() if m["template"] == "staff.news"]
    assert sorted([*asked, *sent]) == sorted([CHAT["super"], CHAT["ops"]])
    db.rollback()
    ends = db.scalars(
        select(NotificationDelivery.status).where(
            NotificationDelivery.template == "staff.news",
            NotificationDelivery.channel == "telegram",
        )
    ).all()
    assert sorted(ends) == ["accepted", "unknown"]


@pytest.mark.parametrize("what", ["switched_off", "another_role", "blocked", "decided"])
def test_whoever_is_no_longer_staff_or_lost_the_role_gets_nothing(
    db: DbSession, staff: dict[str, Any], clock: Clock, what: str
) -> None:
    seller_id = _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(9))
    with session_scope() as side:
        assert staff_news.tell_what_waits(side, clock.at(9, 1)) == 2
        assert staff_news.tell_at_once(side, clock.now) == 0  # the morning's message has it
    seller_id2 = _applies(staff, "0911000022", "Two")
    _came_in(db, clock.at(9, 2))
    with session_scope() as side:
        assert staff_news.tell_at_once(side, clock.at(9, 3)) == 2
    ops = _person(db, "0911000301")
    if what == "switched_off":
        db.execute(update(StaffMember).where(StaffMember.user_id == ops.id).values(is_active=False))
    elif what == "another_role":
        db.execute(update(StaffMember).where(StaffMember.user_id == ops.id).values(role="finance"))
    elif what == "blocked":
        db.execute(update(User).where(User.id == ops.id).values(status="blocked"))
    db.commit()
    if what == "decided":
        for one in (seller_id, seller_id2):
            approve_seller(staff["super"], one)
    run_once(clock.at(9, 4), jobs=(), outbox_limit=None)
    assert _said("ops") == []
    assert len(_said("super")) == (0 if what == "decided" else 2)
    # And from then on.
    _applies(staff, "0911000023", "Three")
    _came_in(db, clock.at(12))
    _work(clock.at(12, 1))
    _work(clock.at(8, 30, day=1))
    assert (len(_said("ops")) > 0) == (what == "decided")


# == a shop of one's own (D-098) ==============================================================


def test_about_a_shop_of_ones_own_it_says_that_another_must_decide(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _morning(clock)
    seller_id = _applies(staff, "0911000021", "Own shop")
    ops = _person(db, "0911000301")
    db.add(SellerMember(seller_id=uuid.UUID(seller_id), user_id=ops.id, role="manager"))
    db.commit()
    _came_in(db, clock.at(10))
    _work(clock.at(10, 1))
    own = "This is your own: another member of staff must decide."
    assert _said("ops")[-1].endswith(f"A shop applied: Own shop. {own}")
    assert own not in _said("super")[-1]
    _work(clock.at(8, 30, day=1))
    assert "1 of them your own: another member of staff must decide." in _said("ops")[-1]
    assert "your own" not in _said("super")[-1]


# == nothing about a person ===================================================================


def test_a_message_says_nothing_about_a_person_and_nothing_that_somebody_wrote(
    db: DbSession, staff: dict[str, Any], clock: Clock
) -> None:
    _morning(clock)
    seller_id = _applies(staff, "0911000021", "Name {code}")
    db.execute(update(Store).where(Store.seller_id == uuid.UUID(seller_id))
               .values(name="  Two\nlines\x07\u2028 "))  # fmt: skip
    _came_in(db, clock.at(10))
    _work(clock.at(10, 1))
    assert _said("super")[-1].endswith("• A shop applied: Two lines")
    db.rollback()
    # What is kept: a number and which message it was.
    for note in db.scalars(select(Notification).where(Notification.template.like("staff.%"))):
        if note.template in staff_news.TEMPLATES:
            assert set(note.params) == {"notice_id", "count"}
    for bad in (
        {"news": [{"kind": "shop_applied", "name": "a\nb"}]},
        {"news": [{"kind": "problem_reported", "code": "0911223344"}]},
        {"news": [{"kind": "somebody", "name": "x"}]}, {"news": []},
    ):  # fmt: skip
        with pytest.raises(texts.UnsafeText):
            texts.render_telegram("staff.news", bad, "en")
    for bad in (
        {"lists": [{"key": "problems", "count": "3"}]},
        {"lists": [{"key": "x", "count": 1}]},
    ):
        with pytest.raises(texts.UnsafeText):
            texts.render_telegram("staff.waiting", bad, "am")


# == the email ================================================================================


def _with_email(db: DbSession, phone: str, *, confirmed: bool = True) -> User:
    user = _person(db, phone)
    user.telegram_id = user.telegram_linked_at = None
    user.email, user.language = "ops@example.com", "en"
    user.password_hash, user.password_changed_at = "test-only", datetime.now(UTC)
    user.email_confirmed_at = datetime.now(UTC) if confirmed else None
    db.commit()
    return user


def test_without_telegram_the_morning_message_comes_by_email_once(
    db: DbSession, staff: dict[str, Any], clock: Clock, email_on: SmtpStandIn
) -> None:
    _with_email(db, "0911000301")
    _applies(staff, "0911000021", "Selam Shoes")
    _came_in(db, clock.at(8, 10))
    _work(clock.at(8, 11))
    assert email_on.taken == []  # at once is Telegram's alone
    for minute in (30, 35, 50):
        _work(clock.at(8, minute))
    (mail,) = [taken.message for taken in email_on.taken]
    words = mail.get_body(("plain",)).get_content()
    assert "What waits for you" in str(mail["Subject"])
    assert "እርስዎን የሚጠብቁ ሥራዎች" in str(mail["Subject"])
    assert "Seller applications: 1, the oldest since" in words
    assert "http://testserver/en/admin" in words
    assert "Selam" not in words
    db.rollback()
    assert db.scalars(select(EmailRecord.purpose)).all() == ["notice"]


@pytest.mark.parametrize("why", ["not_confirmed", "no_longer_staff", "no_room", "evening"])
def test_no_email_goes_out(
    db: DbSession, staff: dict[str, Any], clock: Clock, email_on: SmtpStandIn, why: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    user = _with_email(db, "0911000301", confirmed=why != "not_confirmed")
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(8, 10))
    with session_scope() as side:
        staff_news.tell_what_waits(side, clock.at(8, 30))
    if why == "no_longer_staff":
        db.execute(
            update(StaffMember).where(StaffMember.user_id == user.id).values(is_active=False)
        )
        db.commit()
    if why == "no_room":
        monkeypatch.setattr("markx.notifications.email.NOTICES_PER_ACCOUNT_PER_DAY", 0)
    if why == "evening":
        clock.at(20, 1)
    for _ in range(2):
        run_once(clock.now, jobs=(), outbox_limit=None)
    assert email_on.taken == []


def test_whoever_blocked_the_bot_gets_the_morning_message_by_email(
    db: DbSession, staff: dict[str, Any], clock: Clock, email_on: SmtpStandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _with_email(db, "0911000301")
    _on_telegram(db, "0911000301", CHAT["ops"])
    asked = _telegram_answers(monkeypatch, PushErrorCode.RECIPIENT_BLOCKED)
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(8, 5))
    _work(clock.at(8, 6))
    assert CHAT["ops"] in asked
    assert email_on.taken == []
    _applies(staff, "0911000022", "Two")
    _came_in(db, clock.at(8, 20))
    for minute in (30, 45):
        _work(clock.at(8, minute))
    assert len(email_on.taken) == 1


def test_an_email_that_may_have_gone_out_is_never_tried_again(
    db: DbSession, staff: dict[str, Any], clock: Clock, email_on: SmtpStandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _with_email(db, "0911000301")
    _applies(staff, "0911000021", "One")
    _came_in(db, clock.at(8, 10))
    with monkeypatch.context() as patch:

        def dies(*_: Any) -> None:
            raise Crash

        patch.setattr(staff_news.email, "send_reserved", dies)
        with pytest.raises(Crash):
            _work(clock.at(8, 30))
    _work(clock.at(9, 30))
    assert email_on.taken == []


# == the one place that counts ================================================================


def test_each_list_counts_what_waits_there_and_each_role_gets_its_own(
    db: DbSession, clock: Clock
) -> None:
    bazaar = Bazaar(db)
    admin = _person(db, "0911000200").id
    now = datetime.now(UTC)

    def waits(role: str = "super_admin") -> dict[str, int]:
        db.rollback()
        return {w.key: w.count for w in waiting.what_waits(db, now, user_id=admin, role=role)}

    assert waits() == {}
    delivered = Delivered(bazaar)
    item = delivered.part()["items"][0]["id"]
    assert delivered.report().status_code == 200
    assert waits() == {}  # it waits for its shop first (D-176)
    no = {"way": "none", "reason": "It is what the page says."}
    assert bazaar.a.post(f"{delivered.seller}/problem/answer", json=no).status_code == 200
    # A parcel of the shop's own rider, late since yesterday; the first one is delivered.
    from tests.factories import add_to_cart, checkout

    add_to_cart(delivered.buyer, bazaar.a256["id"], 1)
    address = delivered.buyer.get("/me/addresses").json()[0]["id"]
    order = checkout(delivered.buyer, address, {"alpha": "seller_rider"}).json()
    late = order["seller_orders"][0]["id"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{late}/confirm", json={}).status_code == 200
    assert "dispatch" not in waits()  # not late yet: it waits for its shop
    ApiClient().post("/product-requests", json={"query": "Loom", "contact_phone": "0911445566"})
    link_id, token = make_staff_link(bazaar.staff, StaffRole.SUPPORT)
    newcomer, _ = bazaar.buyer()
    assert accept_staff_link(newcomer, token)
    assert link_id
    for statement in (
        "update seller_orders set confirmed_at = now() - interval '30 days' where id = :late",
        "insert into ops_alerts (id, key, source, severity, summary) values "
        "(gen_random_uuid(), 'x', 'watch', 'critical', 'x')",
        "insert into reports (id, target_type, target_id, reason) values "
        "(gen_random_uuid(), 'product', :product, 'counterfeit')",
        "insert into data_requests (id, user_id, kind) values (gen_random_uuid(), :user, 'export')",
        "insert into telegram_removals (id, user_id, telegram_id, was_connected, route, status, "
        "asked_at) values (gen_random_uuid(), :user, 5, false, 'staff', 'waiting_for_staff', now())",
        "insert into seller_bills (id, seller_id, month, sales_santim, fees_santim, "
        "reversals_santim, credit_santim, total_santim) values "
        "(gen_random_uuid(), :shop, '2026-11-01', 100, 3, 0, 0, 3)",
        # A shop says that it has paid its bill (D-175).
        "insert into seller_bill_claims (id, bill_id, said_by_user_id, paid_on, method, "
        "amount_santim, reference) select gen_random_uuid(), id, :user, '2026-12-01', 'telebirr', "
        "3, 'BFG7H2K1LM' from seller_bills",
        "insert into reviews (id, order_item_id, buyer_user_id, product_id, seller_id, "
        "product_rating, seller_rating, moderation_status, held_reason) values "
        "(gen_random_uuid(), :item, :user, :product, :shop, 5, 5, 'held', 'x')",
        "update offers set status = 'stale', hidden_at = now() where id = :offer",
        "insert into products (id, category_id, slug, status) select gen_random_uuid(), "
        "category_id, 'proposed', 'pending_review' from products limit 1",
        "update sellers set review_state = 'pending', status = 'applied', "
        "verification_level = 0 where id = :beta",
        # Its yearly check is due (D-195).
        "update sellers set recheck_due_on = current_date - 1 where id = :shop",
        # Another shop brings posts of the same channel (D-210).
        "insert into brought_channels (id, channel_id, seller_id, state, held_at) values "
        "(gen_random_uuid(), -100123, :shop, 'held', now())",
    ):
        values = {
            "late": late, "product": bazaar.product["id"], "user": admin, "shop": bazaar.a_id,
            "item": item, "offer": bazaar.a256["id"], "beta": bazaar.b_id,
        }  # fmt: skip
        asked = {k: v for k, v in values.items() if f":{k}" in statement}
        db.execute(text(statement), asked)
    db.commit()
    everything = waits()
    assert everything == {one.key: 1 for one in waiting.LISTS}
    assert list(everything) == [one.key for one in waiting.LISTS]  # the most urgent first
    # C.4 and D-070: each role its own lists, written out here.
    cases = {"problems", "removals", "data_requests", "shops_to_call", "to_call", "asked_for"}
    assert set(waits("operations")) == cases | {
        "orders", "alerts", "applications", "dispatch", "reports", "reviews", "yearly_checks",
        "channels",
    }  # fmt: skip
    assert set(waits("support")) == cases | {"orders", "alerts", "reports", "reviews"}
    assert set(waits("catalogue")) == {
        "asked_for", "channels", "proposals", "reports", "reviews",
    }  # fmt: skip
    assert set(waits("finance")) == {"orders", "alerts", "bills", "bill_claims"}
    assert waits("nobody") == {}
    # The page "Problems" has as many as are counted.
    assert len(bazaar.staff.get("/admin/orders/problems").json()) == 1

    # D-098: how many are the reader's own, as the rule itself decides it.
    def own(who: uuid.UUID) -> set[str]:
        db.rollback()
        found = waiting.what_waits(db, now, user_id=who, role="super_admin")
        assert {w.own for w in found} <= {0, 1}
        return {w.key for w in found if w.own}

    colleague = uuid.UUID(newcomer.get("/me").json()["id"])
    buyer = uuid.UUID(delivered.buyer.get("/me").json()["id"])
    assert own(admin) == {"data_requests", "removals", "reviews"}  # as the rows above say
    assert own(colleague) == set()
    assert own(buyer) == {"problems", "dispatch"}
    db.add(SellerMember(seller_id=uuid.UUID(bazaar.a_id), user_id=colleague, role="manager"))
    db.commit()
    of_the_shop = {
        "problems",
        "dispatch",
        "reviews",
        "bills",
        "bill_claims",
        "yearly_checks",
        "channels",
    }
    assert own(colleague) == of_the_shop
    for kind, thing in (
        ("offer", bazaar.a256["id"]),
        ("store", db.scalar(select(Store.id).where(Store.seller_id == uuid.UUID(bazaar.a_id)))),
        ("review", db.scalar(text("select id from reviews"))),
    ):
        db.execute(
            text("update reports set target_type = :kind, target_id = :thing"),
            {"kind": kind, "thing": thing},
        )
        db.commit()
        assert own(colleague) == of_the_shop | {"reports"}, kind
        assert ("reports" in own(admin)) == (kind == "review")  # the one who wrote it
        assert "reports" not in own(buyer)
    db.execute(text("update reports set reporter_user_id = :who"), {"who": buyer})
    db.execute(
        text("update products set proposed_by_seller_id = :shop where status = 'pending_review'"),
        {"shop": bazaar.a_id},
    )
    db.commit()
    assert "reports" in own(buyer)
    assert own(colleague) == of_the_shop | {"reports", "proposals"}
    db.execute(
        text("update reports set target_type = 'product', target_id = "
             "(select id from products where status = 'pending_review')")
    )  # fmt: skip
    db.commit()
    assert "reports" in own(colleague)
    # An account of somebody who works in the same shop.
    db.execute(text("update telegram_removals set user_id = :who"), {"who": colleague})
    db.add(SellerMember(seller_id=uuid.UUID(bazaar.a_id), user_id=admin, role="manager"))
    db.commit()
    assert "removals" in own(admin)
    # Whoever checked it first may not approve it.
    assert "removals" not in own(buyer)
    db.execute(
        text("update telegram_removals set checked_by_user_id = :who, checked_at = now()"),
        {"who": buyer},
    )
    db.commit()
    assert "removals" in own(buyer)


def test_what_a_role_may_not_open_or_somebody_else_does_is_not_counted(
    db: DbSession, clock: Clock
) -> None:
    from tests.api.test_d115_digital import Bought, _digital
    from tests.api.test_d132_paying_for_a_digital_item import (
        _ask_for_help,
        _long_ago,
        _say_paid,
    )
    from tests.api.test_d135_staff_and_a_paid_digital_order import _act
    from tests.factories import add_to_cart, checkout, say_where_buyers_pay

    bazaar = Bazaar(db)
    admin = _person(db, "0911000200").id
    other = staff_client(db, "0911000305", StaffRole.SUPER_ADMIN)
    second = _person(db, "0911000305").id
    now = datetime.now(UTC)

    def waits(who: uuid.UUID = admin, at: datetime = now) -> dict[str, tuple[int, int]]:
        db.rollback()
        found = waiting.what_waits(db, at, user_id=who, role="super_admin")
        return {w.key: (w.count, w.own) for w in found}

    # Only the reader's own invitation waits for the reader.
    _, token = make_staff_link(other, StaffRole.SUPPORT)
    newcomer, _ = bazaar.buyer()
    assert accept_staff_link(newcomer, token)
    assert (waits(), waits(second)) == ({}, {"new_staff": (1, 0)})
    # A digital case that staff looked at waits for the shop again, for a week.
    say_where_buyers_pay(bazaar.a, bazaar.a_id)
    bought = Bought(bazaar, _digital(bazaar, "key")["offer_id"])
    assert _say_paid(bought).status_code == 200
    _long_ago(db, 25)
    assert _ask_for_help(bought).status_code == 200
    assert waits() == {"problems": (1, 0)}
    looked = _act(bazaar.staff, bought, "look-at-report")
    assert looked.status_code == 200, looked.text
    assert waits() == {}
    assert waits(at=now + timedelta(days=8))["problems"] == (1, 0)
    # A partner courier's parcel waits for staff from the first moment.
    rate = {"method": "partner_courier", "fee_santim": 20_000, "promised_hours": 72}
    rates = f"/admin/delivery/zones/{bazaar.zone['id']}/rates"
    assert bazaar.staff.put(rates, json=rate).status_code == 200
    db.execute(
        update(Offer).where(Offer.id == uuid.UUID(bazaar.a256["id"]))
        .values(delivers_by_partner_courier=True)
    )  # fmt: skip
    db.commit()
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a256["id"], 1)
    placed = checkout(buyer, address, {"alpha": "partner_courier"}).json()
    part = placed["seller_orders"][0]["id"]
    assert "dispatch" not in waits()
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm", json={}).status_code == 200
    assert waits()["dispatch"] == (1, 0)


def test_a_recovery_code_waits_for_a_second_member_of_staff(db: DbSession, clock: Clock) -> None:
    bazaar = Bazaar(db)
    admin = _person(db, "0911000200").id
    staff_client(db, "0911000302", StaffRole.SUPPORT)
    support = _person(db, "0911000302").id
    buyer = uuid.UUID(bazaar.buyer()[0].get("/me").json()["id"])
    now = datetime.now(UTC)

    def waits(who: uuid.UUID) -> list[tuple[str, int, int]]:
        db.rollback()
        found = waiting.what_waits(db, now, user_id=who, role="support")
        return [(w.path, w.count, w.own) for w in found]

    code = AccountRecoveryCode(
        user_id=buyer, code_hash=b"0" * 32, issued_by_user_id=support, needs_approval=True,
        expires_at=now + timedelta(hours=9), usable_from=now,
    )  # fmt: skip
    db.add(code)
    db.commit()
    # Whoever made it hears that another must approve it.
    assert waits(admin) == [("accounts", 1, 0)]
    assert waits(support) == [("accounts", 1, 1)]
    assert len(bazaar.staff.get("/admin/accounts/recovery-codes").json()) == 1
    for ends in (
        {"approved_at": now, "approved_by_user_id": admin},
        {"revoked_at": now, "revoked_reason": "rejected"},
        {"used_at": now}, {"created_at": now - timedelta(days=2), "usable_from": now - timedelta(days=1),
         "expires_at": now - timedelta(minutes=1)},
        {"needs_approval": False},
    ):  # fmt: skip
        with db.begin_nested() as undo:
            db.execute(update(AccountRecoveryCode).values(**ends))
            found = waiting.what_waits(db, now, user_id=admin, role="support")
            assert found == [], ends
            undo.rollback()


def test_each_list_is_opened_by_its_page_and_named_as_in_the_menu() -> None:
    web = Path(__file__).resolve().parents[4] / "apps" / "web"
    desk = web / "src" / "app" / "[lang]" / "admin" / "(desk)"
    menu = (desk / "menu.ts").read_text()
    for one in waiting.LISTS:
        page = one.path.split("?")[0]
        assert (desk / page / "page.tsx").exists(), page
        # The capability that opens the page is the one that is told (C.4, D-070).
        entry = re.search(rf"\[(\[[^\]]*\]|\"[a-z_]+\"), \"{page}\"", menu)
        assert entry, page
        opens = set(re.findall(r'"([a-z_]+)"', entry.group(1)))
        assert {c.value for c in one.capabilities} <= opens, page
        assert set(staff_texts.LISTS[one.key]) == {"en", "am"}
    # A page that opens on something else shows nothing of what waits (D-149).
    paths = {one.key: one.path for one in waiting.LISTS}
    catalog = (desk / paths["proposals"] / "page.tsx").read_text()
    assert paths["proposals"] == "catalog"
    assert 'status: "pending_review"' in catalog
    assert set(staff_texts.LISTS) == {one.key for one in waiting.LISTS}
    for language in ("en", "am"):
        words = json.loads((web / "messages" / f"{language}.json").read_text())["admin"]
        for key, label in (
            ("problems", "navProblems"), ("alerts", "navOps"), ("applications", "navSellers"),
            ("dispatch", "navDispatch"), ("removals", "navAccounts"), ("reviews", "navReviews"),
            ("data_requests", "navDataRequests"), ("reports", "navReports"),
            ("shops_to_call", "navToCall"), ("asked_for", "navAsked"),
        ):  # fmt: skip
            assert staff_texts.LISTS[key][language] == words[label], key


def test_the_worker_does_both() -> None:
    names = [job.name for job in JOBS]
    assert names.index("staff.what_waits") > names.index("staff.tell_at_once")
    assert {job.every for job in JOBS if job.name == "staff.tell_at_once"} == {timedelta(minutes=1)}
    assert staff_news.TOPIC_EMAIL in EMAIL_TOPICS


def test_nothing_is_written_for_what_was_rolled_back(db: DbSession, staff: dict[str, Any]) -> None:
    client, seller_id = start_application(staff["super"], "0911000021")
    assert client.post(f"/seller/{seller_id}/submit").status_code == 422  # papers are missing
    db.rollback()
    assert db.scalars(select(StaffEvent)).all() == []
    assert db.scalars(select(Outbox).where(Outbox.topic == staff_news.TOPIC_EMAIL)).all() == []
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "seller.submit")) is None
