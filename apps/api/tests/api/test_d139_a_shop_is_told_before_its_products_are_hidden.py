"""A shop never disappears without a warning (D-139): told three days before, one
day before and when it happened, once each, by day, only while it is true.

Every test here fails on the code before D-139.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole, User
from markx.audit.models import AuditLog
from markx.catalog.models import Product, ProductVariant
from markx.core import settings_store
from markx.core.db import session_scope
from markx.notifications import delivery, email, texts
from markx.notifications.models import (
    EmailRecord,
    EmailStatus,
    Notification,
    NotificationDelivery,
    Outbox,
)
from markx.notifications.push import PushErrorCode, PushSendError, PushStatus, read_dev_push_outbox
from markx.offers import reminders
from markx.offers import service as offers
from markx.offers.models import Inventory, Offer, PriceReminder, PriceReminderOffer
from markx.orders.deadlines import ADDIS_ABABA
from markx.sellers.models import Seller, SellerMember
from markx.worker.jobs import JOBS
from markx.worker.outbox import EMAIL_TOPICS
from markx.worker.runner import run_once
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import staff_client
from tests.standins.smtp import SmtpStandIn

NO_JOBS: tuple[Any, ...] = ()
# A Monday, ten in the morning in Addis Ababa: the day on which the prices are confirmed.
START = datetime(2027, 3, 1, 10, tzinfo=ADDIS_ABABA)


class Crash(BaseException):
    """The worker process dying: not an Exception, so nothing catches it."""


class Clock:
    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now = START
        for module in (reminders, delivery):
            monkeypatch.setattr(module, "_now", lambda: self.now)

    def day(self, days: int, hour: int = 10, minute: int = 0) -> datetime:
        self.now = (START + timedelta(days=days)).replace(hour=hour, minute=minute)
        return self.now


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    return Clock(monkeypatch)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    """Alpha has three products on sale and Beta one or more, all confirmed at `START`."""
    bazaar = Bazaar(db)
    db.execute(update(Offer).values(price_confirmed_at=START))
    db.query(Outbox).delete()  # what the shops were told while they were made
    db.commit()
    return bazaar


def _hourly(now: datetime) -> int:
    """What the worker does each time: hide what is due, then tell."""
    with session_scope() as db:
        offers.mark_stale_offers(db, now=now)
        return reminders.send_price_reminders(db, now)


def _notes(db: DbSession, seller_id: str) -> list[tuple[str, int, int, str | None]]:
    db.rollback()
    return [
        (n.template, n.params["hidden"], n.params["soon"], n.params["first_day"])
        for n in db.scalars(
            select(Notification)
            .where(Notification.template.like("seller.prices_%"), Notification.channel == "in_app")
            .order_by(Notification.id)
        )
        if n.params["seller_id"] == seller_id
    ]


def _count(db: DbSession, seller_id: str) -> int:
    return int(
        db.scalar(
            select(func.count()).select_from(Offer).where(Offer.seller_id == uuid.UUID(seller_id))
        )
        or 0
    )


def _drain(now: datetime) -> Any:
    report = run_once(now, jobs=NO_JOBS, outbox_limit=None).outbox
    assert report.failed == 0
    return report


def _telegram(db: DbSession, phone: str, telegram_id: int, language: str = "en") -> User:
    user = db.scalars(select(User).where(User.phone == "+251" + phone[1:])).one()
    user.telegram_id = user.bound_telegram_id = telegram_id
    user.telegram_linked_at = datetime.now(UTC)
    user.language = language
    db.commit()
    return user


def _sent(telegram_id: int) -> list[dict[str, Any]]:
    return [
        m for m in read_dev_push_outbox()
        if m["telegram_id"] == telegram_id and m["template"].startswith("seller.prices_")
    ]  # fmt: skip


def _deliveries(db: DbSession) -> list[tuple[str, str | None]]:
    """Of the messages to Alpha's owner, how each ended."""
    db.rollback()
    return [
        (d.status, d.reason)
        for d in db.scalars(
            select(NotificationDelivery)
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .join(User, User.id == Notification.user_id)
            .where(
                NotificationDelivery.template.like("seller.prices_%"),
                User.phone == "+251" + A_PHONE[1:],
            )
            .order_by(NotificationDelivery.created_at)
        )
    ]


# == when, and how often =====================================================================


def test_three_days_before_one_day_before_and_when_it_happened_once_each(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    mine = _count(db, bazaar.a_id)
    said: dict[int, int] = {}
    for day in range(18):
        for hour, minute in ((0, 5), (7, 59), (8, 0), (10, 30), (19, 59), (20, 0), (23, 0)):
            now = clock.day(day, hour, minute)
            before = len(_notes(db, bazaar.a_id))
            _hourly(now)
            if len(_notes(db, bazaar.a_id)) > before:
                # By day only, and at the first moment of it; on the last day when it
                # has happened: at ten.
                assert (hour, minute) == ((10, 30) if day == 14 else (8, 0))
                said[day] = said.get(day, 0) + 1
    # Hidden on the 15th of March: told on the 12th, on the 14th and on the 15th.
    assert _notes(db, bazaar.a_id) == [
        ("seller.prices_ending", 0, mine, "2027-03-15"),
        ("seller.prices_ending", 0, mine, "2027-03-15"),
        ("seller.prices_hidden", mine, 0, None),
    ]
    assert said == {11: 1, 13: 1, 14: 1}


def test_one_message_a_day_for_all_products_however_many_reach_a_stage(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    ids = list(db.scalars(select(Offer.id).where(Offer.seller_id == uuid.UUID(bazaar.a_id))
                          .order_by(Offer.id)))  # fmt: skip
    assert len(ids) >= 2
    # One was confirmed ten days earlier than the others.
    db.execute(update(Offer).where(Offer.id == ids[0])
               .values(price_confirmed_at=START - timedelta(days=10)))  # fmt: skip
    db.commit()
    for day in range(1, 13):
        for hour in (9, 15):
            _hourly(clock.day(day, hour))
    rest = len(ids) - 1
    assert _notes(db, bazaar.a_id) == [
        ("seller.prices_ending", 0, 1, "2027-03-05"),  # the 2nd: three days before
        ("seller.prices_ending", 0, 1, "2027-03-05"),  # the 4th: one day before
        ("seller.prices_hidden", 1, 0, None),  # the 6th
        ("seller.prices_hidden_and_ending", 1, rest, "2027-03-15"),  # the 12th: the others
    ]
    days = db.scalars(
        select(PriceReminder.day).where(PriceReminder.seller_id == uuid.UUID(bazaar.a_id))
    ).all()
    assert len(days) == len(set(days)) == 4


def test_one_press_ends_it_and_a_new_count_begins(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    _hourly(clock.day(11))
    assert len(_notes(db, bazaar.a_id)) == 1
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/offers/check-in", json={}).status_code == 200
    db.execute(update(Offer).where(Offer.seller_id == uuid.UUID(bazaar.a_id))
               .values(price_confirmed_at=clock.now))  # fmt: skip
    db.commit()
    for day in range(12, 22):
        _hourly(clock.day(day))
    assert len(_notes(db, bazaar.a_id)) == 1
    _hourly(clock.day(22))
    assert _notes(db, bazaar.a_id)[-1] == (
        "seller.prices_ending", 0, _count(db, bazaar.a_id), "2027-03-26",
    )  # fmt: skip


def test_a_price_that_may_stand_only_two_days_is_not_warned_about_three_days_before(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    settings_store.set_setting(db, "offers.stale_after_days", 2)
    db.commit()
    _hourly(clock.day(0, 15))
    assert _notes(db, bazaar.a_id) == []
    _hourly(clock.day(1))
    assert _notes(db, bazaar.a_id)[-1][0] == "seller.prices_ending"
    settings_store.set_setting(db, "offers.stale_after_days", 1)
    db.commit()
    assert reminders.where_it_stands(db, uuid.UUID(bazaar.b_id), clock.day(0, 15)).template is None


def test_a_product_is_hidden_only_after_a_warning_on_an_earlier_day(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    """Also when the worker stood still for days, and when staff shorten the time."""
    mine = _count(db, bazaar.a_id)

    def on_sale() -> int:
        db.rollback()
        return int(db.scalar(select(func.count()).select_from(Offer).where(
            Offer.seller_id == uuid.UUID(bazaar.a_id), Offer.status == "active")) or 0)  # fmt: skip

    # The worker is back on the 17th day, three days late, in the night.
    _hourly(clock.day(17, 3))
    assert (on_sale(), _notes(db, bazaar.a_id)) == (mine, [])
    _hourly(clock.day(17, 8))
    # Told today: hidden from tomorrow, and that is the day the message names.
    assert _notes(db, bazaar.a_id) == [("seller.prices_ending", 0, mine, "2027-03-19")]
    _hourly(clock.day(17, 23))
    assert on_sale() == mine
    _hourly(clock.day(18, 0, 5))
    assert on_sale() == 0
    _hourly(clock.day(18, 8))
    assert _notes(db, bazaar.a_id)[-1] == ("seller.prices_hidden", mine, 0, None)

    # Shortened from 14 days to 7 when the prices are 8 days old.
    db.execute(update(Offer).values(status="active", price_confirmed_at=clock.now))
    db.commit()
    _hourly(clock.day(26))
    settings_store.set_setting(db, "offers.stale_after_days", 7)
    db.commit()
    _hourly(clock.day(26, 22))
    assert on_sale() == mine
    _hourly(clock.day(27, 9))
    _hourly(clock.day(28, 9))
    assert on_sale() == 0
    assert [n[0] for n in _notes(db, bazaar.a_id)[-2:]] == [
        "seller.prices_ending", "seller.prices_hidden",
    ]  # fmt: skip


def test_nobody_waits_for_ever_and_nobody_waits_for_what_is_not_on_sale(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    def hidden(day: int, *, keep: bool = False) -> int:
        with session_scope() as side:
            count = offers.mark_stale_offers(side, now=clock.day(day))
            if not keep:
                side.rollback()
        return count

    everything = int(db.scalar(select(func.count()).select_from(Offer)) or 0)
    # The worker comes back after a month, and the messages do not go out: a week from
    # the day on which it found the products due, not from the age of their prices.
    assert hidden(40, keep=True) == 0
    assert hidden(43, keep=True) == 0
    assert hidden(46) == 0
    assert hidden(48) == everything
    # A price that was confirmed since then has a week of its own.
    db.execute(update(Offer).values(price_confirmed_at=START + timedelta(days=41)))
    db.commit()
    assert hidden(56) == 0
    db.execute(update(Offer).values(price_confirmed_at=START, due_unwarned_at=None))
    db.commit()
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.b_id))
               .values(bill_paused_at=START))  # fmt: skip
    db.commit()
    assert hidden(15) == _count(db, bazaar.b_id)
    # With one day there is no time for a warning (said at the setting).
    settings_store.set_setting(db, "offers.stale_after_days", 1)
    db.commit()
    assert hidden(2) == everything


def test_a_much_shorter_time_hides_nothing_unannounced_either(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    """From 14 days to 3, when the prices are 10 days old; and on a day whose message has
    gone already the Seller centre names the day after the next one's warning."""
    alpha = uuid.UUID(bazaar.a_id)
    _hourly(clock.day(10, 7))
    settings_store.set_setting(db, "offers.stale_after_days", 3)
    db.commit()
    _hourly(clock.day(10, 9))
    assert _notes(db, bazaar.a_id)[-1][0::3] == ("seller.prices_ending", "2027-03-12")
    settings_store.set_setting(db, "offers.stale_after_days", 4)
    db.commit()
    assert reminders.where_it_stands(db, alpha, clock.day(10, 10)).first_day == date(2027, 3, 13)
    said = []
    for day in range(11, 14):
        for hour in (0, 9):
            _hourly(clock.day(day, hour))
            db.rollback()
            left = db.scalar(select(func.count()).select_from(Offer).where(
                Offer.seller_id == alpha, Offer.status == "active"))  # fmt: skip
            said.append((day, hour, left, _notes(db, bazaar.a_id)[-1][0]))
    mine = _count(db, bazaar.a_id)
    ending, gone = "seller.prices_ending", "seller.prices_hidden"
    assert said == [
        (11, 0, mine, ending), (11, 9, mine, ending),
        (12, 0, 0, ending), (12, 9, 0, gone), (13, 0, 0, gone), (13, 9, 0, gone),
    ]  # fmt: skip


def test_a_time_set_by_mistake_and_set_back_leaves_nothing_behind(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    """The waiting that began under the short time is no waiting under the next one."""

    def limit(days: int) -> None:
        settings_store.set_setting(db, "offers.stale_after_days", days)
        db.commit()

    limit(3)
    _hourly(clock.day(4, 21))  # due, and found so in the evening
    limit(14)
    for day in range(5, 13):
        _hourly(clock.day(day, 21))
    limit(7)
    with session_scope() as side:
        assert offers.mark_stale_offers(side, now=clock.day(12, 22)) == 0
    _hourly(clock.day(13, 9))
    assert _notes(db, bazaar.a_id)[-1][0::3] == ("seller.prices_ending", "2027-03-15")


def test_since_when_it_is_hidden_stays_when_the_shop_touches_the_product(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    now = datetime.now(UTC)
    db.execute(update(Offer).values(price_confirmed_at=now - timedelta(days=60)))
    db.commit()
    with session_scope() as side:
        assert offers.mark_stale_offers(side, now=now - timedelta(days=21)) == 0
        noon = (now - timedelta(days=21)).astimezone(ADDIS_ABABA).replace(hour=12)
        assert reminders.send_price_reminders(side, noon) == 2
    with session_scope() as side:
        assert offers.mark_stale_offers(side, now=now - timedelta(days=20)) == 3
    since = (now - timedelta(days=20)).astimezone(ADDIS_ABABA).date()
    assert reminders.where_it_stands(db, uuid.UUID(bazaar.a_id), now).hidden_from == since
    offer = db.scalars(select(Offer.id).where(Offer.seller_id == uuid.UUID(bazaar.a_id))
                       .order_by(Offer.id)).all()  # fmt: skip
    for one in offer:
        path = f"/seller/{bazaar.a_id}/offers/{one}"
        assert bazaar.a.put(f"{path}/stock", json={"on_hand": 4}).status_code == 200
        assert bazaar.a.patch(path, json={"warranty_months": 3}).status_code == 200
    db.rollback()
    prices = reminders.where_it_stands(db, uuid.UUID(bazaar.a_id), now)
    assert (prices.hidden, prices.hidden_from) == (len(offer), since)


def test_when_staff_let_a_price_stand_longer_the_warnings_begin_anew(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    for day in (11, 13):
        _hourly(clock.day(day))
    settings_store.set_setting(db, "offers.stale_after_days", 30)
    db.commit()
    said = []
    for day in range(14, 33):
        before = len(_notes(db, bazaar.a_id))
        _hourly(clock.day(day, 11))
        if len(_notes(db, bazaar.a_id)) > before:
            said.append((day, _notes(db, bazaar.a_id)[-1][0]))
    assert said == [
        (27, "seller.prices_ending"), (29, "seller.prices_ending"), (30, "seller.prices_hidden"),
    ]  # fmt: skip
    # What is hidden stays told, whatever the setting says afterwards; and it was hidden
    # on the day it was.
    settings_store.set_setting(db, "offers.stale_after_days", 60)
    db.commit()
    before = len(_notes(db, bazaar.a_id))
    _hourly(clock.day(33))
    assert len(_notes(db, bazaar.a_id)) == before
    listed = reminders.shops_to_call(db, clock.now)["shops"]
    assert {shop["hidden_from"] for shop in listed} == {date(2027, 3, 31)}


def test_a_very_large_shop_is_told_too(
    bazaar: Bazaar, db: DbSession, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reminders, "_AT_ONCE", 1)
    mine = _count(db, bazaar.a_id)
    assert mine > 1
    _hourly(clock.day(11))
    db.rollback()
    assert len(db.scalars(select(PriceReminderOffer)).all()) == mine + _count(db, bazaar.b_id)
    assert reminders._AT_ONCE * 7 < 65535


# == who is told, and who is not ===============================================================


def test_only_a_shop_with_something_on_sale_is_told(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    alpha, beta = uuid.UUID(bazaar.a_id), uuid.UUID(bazaar.b_id)
    now = clock.day(11)
    offers_of = select(Offer.id).where(Offer.seller_id == alpha)

    def told() -> int:
        db.commit()
        with session_scope() as side:
            sent = reminders.send_price_reminders(side, now)
            side.rollback()
        return sent

    assert told() == 2
    # Nothing left on the shelf.
    db.execute(update(Inventory).where(Inventory.offer_id.in_(offers_of)).values(on_hand=0))
    assert told() == 1
    # All that is there is promised to buyers.
    db.execute(update(Inventory).where(Inventory.offer_id.in_(offers_of))
               .values(on_hand=2, reserved=2))  # fmt: skip
    assert told() == 1
    # Made to order needs no shelf, and a digital one has none.
    one = db.scalars(offers_of.order_by(Offer.id).limit(1)).one()
    db.execute(update(Offer).where(Offer.id == one).values(made_to_order_days=5))
    assert told() == 2
    assert reminders.where_it_stands(db, alpha, now).soon == 1
    digital = {"made_to_order_days": None, "digital_delivery": "key", "condition": "new",
               "delivers_by_seller_rider": False, "delivers_by_partner_courier": False,
               "offers_shop_collection": False}  # fmt: skip
    db.execute(update(Offer).where(Offer.id == one).values(**digital))
    assert told() == 2
    # A version or a product that buyers do not see.
    version = db.scalars(select(Offer.variant_id).where(Offer.id == one)).one()
    for table, where in (
        (ProductVariant, ProductVariant.id == version),
        (Product, Product.id == uuid.UUID(bazaar.product["id"])),
    ):
        gone = {"is_active": False} if table is ProductVariant else {"status": "archived"}
        back = {"is_active": True} if table is ProductVariant else {"status": "approved"}
        db.execute(update(table).where(where).values(**gone))
        db.commit()
        assert reminders.where_it_stands(db, alpha, now).template is None, gone
        db.execute(update(table).where(where).values(**back))
    db.execute(update(Offer).where(Offer.id == one).values(status="paused"))
    assert told() == 1
    # A shop that is suspended, closed, or paused for its bill.
    for change in ({"status": "suspended"}, {"status": "closed"}, {"bill_paused_at": START}):
        db.execute(update(Seller).where(Seller.id == beta).values(**change))
        assert told() == 0, change
        db.execute(update(Seller).where(Seller.id == beta)
                   .values(status="active", bill_paused_at=None))  # fmt: skip
    assert told() == 1


def test_the_owner_and_who_may_change_offers_are_told_and_nobody_else(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    members = {}
    for n, role in enumerate(("manager", "catalogue", "orders", "finance")):
        person = User(phone=f"+25191177000{n}", language="en")
        db.add(person)
        db.flush()
        db.add(SellerMember(seller_id=uuid.UUID(bazaar.a_id), user_id=person.id, role=role))
        members[role] = person.id
    left = User(phone="+251911770009", language="en")
    db.add(left)
    db.flush()
    db.add(SellerMember(seller_id=uuid.UUID(bazaar.a_id), user_id=left.id, role="manager",
                        is_active=False))  # fmt: skip
    barred = User(phone="+251911770008", language="en", status="blocked")
    db.add(barred)
    db.flush()
    db.add(SellerMember(seller_id=uuid.UUID(bazaar.a_id), user_id=barred.id, role="manager"))
    db.commit()
    _hourly(clock.day(11))
    db.rollback()
    told = {
        n.user_id for n in db.scalars(select(Notification))
        if n.template == "seller.prices_ending" and n.params["seller_id"] == bazaar.a_id
    }  # fmt: skip
    owner = db.scalars(select(User.id).where(User.phone == "+251" + A_PHONE[1:])).one()
    assert told == {owner, members["manager"], members["catalogue"]}


# == Telegram ====================================================================================


def test_the_telegram_message_says_it_in_both_languages_with_the_button_and_the_link(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    count = _count(db, bazaar.a_id)
    for telegram_id, language, words, button, where in (
        (7101, "en", f"from 15 Mar 2027 buyers can no longer order {count} of your products",
         "✔ All my prices and stock are still right", "/en/"),
        (7101, "am", f"ገዢዎች {count} ምርቶችዎን ማዘዝ አይችሉም", "✔ ሁሉም ዋጋዎቼና የዕቃ ብዛቶቼ አሁንም ትክክል ናቸው", "/am/"),
    ):  # fmt: skip
        user = _telegram(db, A_PHONE, telegram_id, language)
        db.execute(update(PriceReminder).values(day=PriceReminder.day - 30))
        db.query(PriceReminderOffer).delete()
        db.commit()
        before = len(_sent(telegram_id))
        _hourly(clock.day(11))
        _drain(datetime.now(UTC))
        (message,) = _sent(telegram_id)[before:]
        text = texts.render_telegram(message["template"], message["params"], user.language)
        assert words in text
        assert "14" in text
        assert "{" not in text
        ((press,), (link,)) = message["reply_markup"]["inline_keyboard"]
        assert press == {"text": button, "callback_data": "checkin"}
        assert link["url"].endswith(f"{where}seller/{bazaar.a_id}/offers")


def test_what_telegram_says_is_what_is_true_when_it_is_sent(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    _telegram(db, A_PHONE, 7102)
    mine = select(Offer.id).where(Offer.seller_id == uuid.UUID(bazaar.a_id)).order_by(Offer.id)
    count = _count(db, bazaar.a_id)
    _hourly(clock.day(11))
    # One is confirmed before the worker comes to the message: one less is said.
    db.execute(update(Offer).where(Offer.id == db.scalars(mine.limit(1)).one())
               .values(price_confirmed_at=clock.now))  # fmt: skip
    db.commit()
    _drain(datetime.now(UTC))
    (message,) = _sent(7102)
    assert message["params"]["soon"] == count - 1
    # All are: nothing is said.
    _hourly(clock.day(13))
    db.execute(update(Offer).values(price_confirmed_at=clock.now))
    db.commit()
    _drain(datetime.now(UTC))
    assert len(_sent(7102)) == 1
    assert _deliveries(db)[-1] == ("skipped", "no_longer_true")


def test_a_worker_that_comes_late_in_the_evening_waits_for_the_morning(
    bazaar: Bazaar, db: DbSession, clock: Clock
) -> None:
    _telegram(db, A_PHONE, 7103)
    _hourly(clock.day(11, 19, 59))
    clock.day(11, 20, 1)
    _drain(clock.now)
    assert _sent(7103) == []
    db.rollback()
    waits = db.scalars(select(Outbox.run_after).where(Outbox.status == "pending")).all()
    assert set(waits) == {START.replace(hour=8) + timedelta(days=12)}
    _drain(clock.day(12, 8, 0))
    assert len(_sent(7103)) == 1
    # It is that day's message now: the day has no second one, whoever comes first.
    _hourly(clock.day(12, 8, 5))
    assert len(_notes(db, bazaar.a_id)) == 1
    # Not when the day has something new to say: the products are hidden by then, and the
    # worker comes to the old message before it makes the new one.
    _hourly(clock.day(13, 19, 59))
    clock.day(13, 21)
    _drain(clock.now)
    with session_scope() as side:
        offers.mark_stale_offers(side, now=clock.day(14, 11))
    _drain(clock.day(15, 8))
    assert len(_sent(7103)) == 1
    _hourly(clock.day(15, 8, 5))
    _drain(clock.now)
    _hourly(clock.day(16, 8))
    _drain(clock.now)
    assert [m["template"] for m in _sent(7103)] == ["seller.prices_ending", "seller.prices_hidden"]


def test_the_same_message_never_goes_out_twice_also_when_the_worker_stops_in_the_middle(
    bazaar: Bazaar, db: DbSession, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    _telegram(db, A_PHONE, 7104)

    class Dies:
        provider = "stand-in"
        sent = 0

        def send(self, **_: Any) -> None:
            Dies.sent += 1
            raise Crash

    # It dies while it makes the messages: none is made, and the next run makes them.
    with monkeypatch.context() as patch:
        real = reminders.notifications.notify

        def notify(*args: Any, **kwargs: Any) -> Any:
            real(*args, **kwargs)
            raise Crash

        patch.setattr(reminders.notifications, "notify", notify)
        with pytest.raises(Crash):
            _hourly(clock.day(11))
    assert _notes(db, bazaar.a_id) == []
    _hourly(clock.now)
    _hourly(clock.now)
    assert len(_notes(db, bazaar.a_id)) == 1

    # It dies while Telegram takes the message: that may have arrived, so never again.
    with monkeypatch.context() as patch:
        patch.setattr("markx.worker.outbox.get_push_sender", lambda: Dies())
        with pytest.raises(Crash):
            _drain(datetime.now(UTC))
    _drain(datetime.now(UTC) + timedelta(hours=2))
    _drain(datetime.now(UTC) + timedelta(days=2))
    assert (Dies.sent, _sent(7104)) == (1, [])
    assert _deliveries(db)[-1] == ("unknown", "interrupted")


@pytest.mark.parametrize(
    ("code", "status", "tries"),
    [
        (PushErrorCode.TIMEOUT, PushStatus.UNKNOWN, 1),  # it may have arrived
        (PushErrorCode.CONNECTION_FAILED, PushStatus.FAILED, 2),  # it certainly did not
        (None, PushStatus.UNKNOWN, 1),  # an error nobody thought of
    ],
)
def test_only_a_message_that_certainly_did_not_go_out_is_tried_again(
    bazaar: Bazaar, db: DbSession, clock: Clock, monkeypatch: pytest.MonkeyPatch,
    code: PushErrorCode | None, status: PushStatus, tries: int,
) -> None:  # fmt: skip
    _telegram(db, A_PHONE, 7105)
    calls: list[str] = []

    class Fails:
        provider = "stand-in"

        def send(self, **given: Any) -> None:
            calls.append(given["template"])
            if len(calls) == 1:
                raise PushSendError(code, status=status) if code else ValueError("x")

    monkeypatch.setattr("markx.worker.outbox.get_push_sender", lambda: Fails())
    _hourly(clock.day(11))
    for hours in (0, 1, 2):
        _drain(datetime.now(UTC) + timedelta(hours=hours))
    assert len(calls) == tries


def test_a_message_that_telegram_never_takes_is_given_up_after_a_day(
    bazaar: Bazaar, db: DbSession, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """D-170: it is tried on when Telegram is away for hours, and not for ever."""
    _telegram(db, A_PHONE, 7106)

    class Away:
        provider = "stand-in"

        def send(self, **_: Any) -> None:
            raise PushSendError(PushErrorCode.CONNECTION_FAILED)

    monkeypatch.setattr("markx.worker.outbox.get_push_sender", Away)
    _hourly(clock.day(11))
    db.execute(update(Notification).values(created_at=clock.now))
    db.commit()
    began = clock.now
    stood: dict[int, str] = {}
    while clock.now < began + timedelta(hours=40):
        _drain(clock.now)
        stood[(clock.now - began) // timedelta(hours=1)] = _deliveries(db)[-1][0]
        clock.now += timedelta(minutes=15)
    assert stood[6] == "retrying"
    assert stood[39] == "failed"


def test_a_member_who_has_left_gets_no_message(bazaar: Bazaar, db: DbSession, clock: Clock) -> None:
    user = _telegram(db, A_PHONE, 7106)
    _hourly(clock.day(11))
    db.execute(update(SellerMember).where(SellerMember.user_id == user.id).values(role="orders"))
    db.commit()
    _drain(datetime.now(UTC))
    assert _sent(7106) == []
    assert _deliveries(db)[-1] == ("skipped", "recipient_not_authorized")


# == email =======================================================================================


def _with_email(db: DbSession, *, confirmed: bool = True) -> User:
    user = db.scalars(select(User).where(User.phone == "+251" + A_PHONE[1:])).one()
    user.email = "owner@example.com"
    user.password_hash = "x"
    user.password_changed_at = datetime.now(UTC)
    user.email_confirmed_at = datetime.now(UTC) if confirmed else None
    db.commit()
    return user


def test_an_owner_without_telegram_gets_one_email(
    bazaar: Bazaar, db: DbSession, clock: Clock, email_on: SmtpStandIn
) -> None:
    _with_email(db)
    count = _count(db, bazaar.a_id)
    _hourly(clock.day(11, 19, 59))
    clock.day(11, 20, 30)
    _drain(clock.now)
    assert email_on.taken == []  # not in the night
    _drain(clock.day(12, 8))
    (mail,) = [taken.message for taken in email_on.taken]
    text = mail.get_body(("plain",)).get_content()
    assert "Your products will soon be off sale" in str(mail["Subject"])
    assert "ምርቶችዎ በቅርቡ ከሽያጭ ይወርዳሉ" in str(mail["Subject"])
    assert f"From 15 Mar 2027 buyers can no longer order {count} of your products." in text
    assert f"/en/seller/{bazaar.a_id}/offers" in text
    assert f"/am/seller/{bazaar.a_id}/offers" in text
    # A notice like those of D-130, counted as one.
    db.rollback()
    assert db.scalars(select(EmailRecord.purpose)).all() == ["notice"]
    _hourly(clock.day(15))
    _drain(clock.now)
    assert len(email_on.taken) == 2


@pytest.mark.parametrize(
    "why", ["not_confirmed", "on_telegram", "confirmed_since", "account_share"]
)
def test_no_email_goes_out(
    bazaar: Bazaar, db: DbSession, clock: Clock, email_on: SmtpStandIn, why: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _with_email(db, confirmed=why != "not_confirmed")
    if why == "on_telegram":
        _telegram(db, A_PHONE, 7107)
    role = {"no_owner_any_more": "finance", "only_a_manager": "manager"}.get(why)
    if why == "only_a_manager":
        db.execute(update(SellerMember).where(SellerMember.seller_id == uuid.UUID(bazaar.a_id))
                   .values(role=role))  # fmt: skip
        db.commit()
    if why == "account_share":
        monkeypatch.setattr("markx.notifications.email.NOTICES_PER_ACCOUNT_PER_DAY", 0)
    _hourly(clock.day(11))
    if why == "confirmed_since":
        db.execute(update(Offer).values(price_confirmed_at=clock.now))
        db.commit()
    if why == "no_owner_any_more":
        db.execute(update(SellerMember).where(SellerMember.seller_id == uuid.UUID(bazaar.a_id))
                   .values(role=role))  # fmt: skip
        db.commit()
    _drain(clock.now)
    assert email_on.taken == []


def test_an_email_is_never_sent_twice_and_one_that_did_not_go_out_is_tried_again(
    bazaar: Bazaar, db: DbSession, clock: Clock, email_on: SmtpStandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _with_email(db)
    _hourly(clock.day(11))
    with monkeypatch.context() as patch:

        def dies(*_: Any) -> None:
            raise Crash

        patch.setattr(reminders.email, "send_reserved", dies)
        with pytest.raises(Crash):
            _drain(clock.now)
    _drain(clock.now + timedelta(hours=1))
    assert email_on.taken == []  # it may have gone out

    # The mail server refuses to talk: that certainly did not go out.
    _hourly(clock.day(13))
    email_on.answers["DATA"] = "451 4.3.0 try again later"
    monkeypatch.setattr(
        reminders.email, "when_again",
        lambda _db, _code, deferred: email.Again(clock.now + timedelta(hours=2), deferred + 1),
    )  # fmt: skip
    _drain(clock.now)
    assert email_on.taken == []
    email_on.answers.clear()
    clock.now += timedelta(hours=3)
    _drain(clock.now)
    assert len(email_on.taken) == 1


def test_an_email_that_may_have_gone_out_is_never_tried_again(
    bazaar: Bazaar, db: DbSession, clock: Clock, email_on: SmtpStandIn,
    monkeypatch: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    _with_email(db)
    calls: list[int] = []

    def unknown(*_: Any) -> None:
        calls.append(1)
        raise email.EmailSendError(email.EmailErrorCode.EMAIL_DEFERRED, status=EmailStatus.UNKNOWN)

    monkeypatch.setattr(reminders.email, "send_reserved", unknown)
    _hourly(clock.day(11))
    for hour in (10, 14, 18):
        _drain(clock.day(11, hour))
    assert calls == [1]


def test_emails_about_prices_leave_room_for_what_changed_about_a_sign_in(
    bazaar: Bazaar, db: DbSession, clock: Clock, email_on: SmtpStandIn
) -> None:
    """At most half of the day's notices; the others wait an hour, and are given up
    after a day."""
    _with_email(db)
    settings_store.set_setting(db, "email.daily_notices", 2)
    beta = PriceReminder(seller_id=uuid.UUID(bazaar.b_id), day=date(2027, 3, 11), hidden=1, soon=0,
                         template="seller.prices_hidden", mailed_at=clock.day(11, 9))  # fmt: skip
    db.add(beta)
    db.commit()
    _hourly(clock.day(11))
    for hour in (10, 12, 19):
        _drain(clock.day(11, hour))
    assert email_on.taken == []
    db.rollback()
    assert db.scalars(select(EmailRecord)).all() == []  # none of the room was taken
    (waits,) = db.scalars(
        select(Outbox.run_after).where(Outbox.topic == reminders.TOPIC_EMAIL,
                                       Outbox.status == "pending")).all()  # fmt: skip
    assert waits == clock.day(12, 8)
    clock.day(12, 9)  # a day after the other one
    _drain(clock.now)
    assert len(email_on.taken) == 1
    assert reminders.TOPIC_EMAIL in EMAIL_TOPICS

    # Never in the way for longer than a day.
    _hourly(clock.day(13))
    db.execute(update(PriceReminder).where(PriceReminder.seller_id == uuid.UUID(bazaar.b_id))
               .values(mailed_at=clock.day(14, 19)))  # fmt: skip
    db.commit()
    clock.day(13)
    _drain(clock.now)
    db.rollback()
    clock.day(14, 11)
    _drain(clock.now)
    db.rollback()
    left = db.scalars(select(Outbox).where(Outbox.topic == reminders.TOPIC_EMAIL,
                                           Outbox.status == "pending")).all()  # fmt: skip
    assert left == []
    assert len(email_on.taken) == 1


# == the Seller centre and the staff ===============================================================


def test_the_first_page_of_the_seller_centre_says_the_same(bazaar: Bazaar, db: DbSession) -> None:
    def said(who: ApiClient, seller_id: str) -> Any:
        response = who.get(f"/seller/{seller_id}/summary")
        assert response.status_code == 200, response.text
        return response.json()["prices"]

    alpha = uuid.UUID(bazaar.a_id)
    count = _count(db, bazaar.a_id)
    db.execute(update(Offer).values(price_confirmed_at=datetime.now(UTC)))
    db.commit()
    assert said(bazaar.a, bazaar.a_id) is None
    now = datetime.now(UTC)
    db.execute(update(Offer).values(price_confirmed_at=now - timedelta(days=12)))
    db.commit()
    day = (now + timedelta(days=2)).astimezone(ADDIS_ABABA).date().isoformat()
    assert said(bazaar.a, bazaar.a_id) == {
        "hidden": 0, "soon": count, "first_day": day, "limit_days": 14,
    }  # fmt: skip
    db.execute(update(Offer).values(status="stale"))
    db.commit()
    assert said(bazaar.a, bazaar.a_id)["hidden"] == count
    # Only to who may confirm them.
    db.execute(update(SellerMember).where(SellerMember.seller_id == alpha)
               .values(role="finance"))  # fmt: skip
    db.commit()
    assert said(bazaar.a, bazaar.a_id) is None


def test_staff_see_whom_to_call_and_that_they_looked_is_written_down(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    now = datetime.now(UTC)
    alpha, beta = uuid.UUID(bazaar.a_id), uuid.UUID(bazaar.b_id)
    db.execute(update(Offer).values(price_confirmed_at=now))
    db.commit()
    assert bazaar.staff.get("/admin/offers/shops-to-call").json() == {
        "limit_days": 14, "soon_days": 3, "more": False, "wrong_goods_days": 30, "shops": [],
    }  # fmt: skip
    db.execute(update(Offer).where(Offer.seller_id == alpha)
               .values(price_confirmed_at=now - timedelta(days=13)))  # fmt: skip
    db.execute(update(Offer).where(Offer.seller_id == beta)
               .values(price_confirmed_at=now - timedelta(days=20), status="stale",
                       updated_at=now - timedelta(days=6)))  # fmt: skip
    db.commit()
    _telegram(db, A_PHONE, 7108)
    body = bazaar.staff.get("/admin/offers/shops-to-call").json()
    first, second = body["shops"]
    since = (now - timedelta(days=6)).astimezone(ADDIS_ABABA).date()
    assert (first["seller_id"], first["hidden"], first["soon"], first["hidden_from"]) == (
        bazaar.b_id, _count(db, bazaar.b_id), 0, since.isoformat(),
    )  # fmt: skip
    assert first["contact_phone"].startswith("+251")
    assert (second["seller_id"], second["hidden"], second["soon"]) == (
        bazaar.a_id, 0, _count(db, bazaar.a_id),
    )  # fmt: skip
    assert second["told_on"] is None
    assert (first["owner_on_telegram"], second["owner_on_telegram"]) == (False, True)
    assert date.fromisoformat(second["first_day"]) >= now.astimezone(ADDIS_ABABA).date()
    db.rollback()
    looked = db.scalars(select(AuditLog).where(AuditLog.action == "shops_to_call.viewed")).all()
    assert len(looked) == 1  # one line an hour
    # A colleague's look is a line of its own.
    support = staff_client(db, "0911990078", StaffRole.SUPPORT)
    assert support.get("/admin/offers/shops-to-call").status_code == 200
    db.rollback()
    looked = db.scalars(select(AuditLog).where(AuditLog.action == "shops_to_call.viewed")).all()
    assert len({line.actor_user_id for line in looked}) == 2
    # When MarkX last wrote, and that there are more than fit.
    db.add(PriceReminder(seller_id=alpha, day=date(2026, 12, 1), template="seller.prices_ending",
                         hidden=0, soon=1, first_day=date(2026, 12, 4)))  # fmt: skip
    db.commit()
    monkeypatch.setattr(reminders, "SHOPS_SHOWN", 1)
    body = bazaar.staff.get("/admin/offers/shops-to-call").json()
    assert (body["more"], [shop["seller_id"] for shop in body["shops"]]) == (True, [bazaar.b_id])
    monkeypatch.undo()
    body = bazaar.staff.get("/admin/offers/shops-to-call").json()
    assert (body["more"], body["shops"][1]["told_on"]) == (False, "2026-12-01")
    # Not a role that has nothing to do with it, and not a shop.
    finance = staff_client(db, "0911990077", StaffRole.FINANCE)
    assert finance.get("/admin/offers/shops-to-call").status_code == 403
    assert error_code(bazaar.a.get("/admin/offers/shops-to-call"))
    # Staff cannot confirm a price: it is the shop's own word.
    refused = bazaar.staff.post(f"/seller/{bazaar.a_id}/offers/check-in", json={})
    assert refused.status_code in (401, 403, 404)


def test_the_worker_does_it_right_after_hiding() -> None:
    names = [job.name for job in JOBS]
    assert names.index("offers.price_reminders") == names.index("offers.mark_stale") + 1
