"""D-170: what the play of a whole month found, each with a small test of its own. Every test here
fails on the code before D-170."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any, ClassVar

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.billing.models import SellerBill
from markx.core.brand import BRAND
from markx.notifications.models import Notification, NotificationDelivery
from markx.notifications.push import PushErrorCode, PushSendError, PushStatus
from markx.ops import checks
from markx.orders import service
from markx.orders.models import KeptOrderNews, SellerOrder
from markx.worker import outbox
from tests.api.test_d134_did_you_get_it import Sent
from tests.api.test_d166_news_reach_whoever_has_no_telegram import _set
from tests.api.test_d167_a_guest_keeps_the_order import TG, Kept
from tests.bazaar import A_PHONE, Bazaar
from tests.conftest import ApiClient
from tests.factories import make_listing
from tests.money import complete_sale, say_where_shops_pay
from tests.standins.smtp import SmtpStandIn


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


def _category(bazaar: Bazaar) -> str:
    return str(bazaar.catalog["phones"])


# -- the cart -------------------------------------------------------------------------------------


def test_what_a_buyer_wrote_for_something_made_to_order_stays_when_they_sign_in(
    bazaar: Bazaar,
) -> None:
    listing = make_listing(
        bazaar.a, bazaar.a_id, _category(bazaar), quantity=0, made_to_order_days=5
    )
    item = f"/cart/items/{listing['offer_id']}"
    browser = ApiClient()
    said = browser.put(item, json={"quantity": 1, "note": "In green, for Almaz"})
    assert said.status_code == 200, said.text
    browser.sign_in("0911777001")
    (group,) = browser.get("/cart").json()["groups"]
    assert [one["note"] for one in group["items"]] == ["In green, for Almaz"]
    # The newer words win, and a cart without words takes none away.
    for note, expected in (("In red", "In red"), (None, "In red")):
        visitor = ApiClient()
        visitor.put(item, json={"quantity": 1, "note": note})
        visitor.sign_in("0911777001")
        (group,) = visitor.get("/cart").json()["groups"]
        assert [one["note"] for one in group["items"]] == [expected]


# -- "Did you get it?" ----------------------------------------------------------------------------


def test_a_buyer_is_asked_once_although_other_orders_go_out_later(
    bazaar: Bazaar, db: DbSession
) -> None:
    first = Sent(bazaar, db)
    two_days_later = datetime.now(UTC) + timedelta(hours=48)
    db.rollback()
    assert service.ask_about_the_road(db, now=two_days_later) == 1
    db.execute(text("update received_questions set asked_at = now()"))
    db.commit()
    # Another shop's parcel goes out after that. It has nothing to do with this buyer.
    Sent(bazaar, db)
    db.rollback()
    assert service.ask_about_the_road(db, now=two_days_later) == 0
    asked = db.scalars(
        select(Notification).where(
            Notification.template == "order.did_you_get_it", Notification.channel == "in_app"
        )
    ).all()
    assert [one.params["order_code"] for one in asked] == [first.code]


# -- "Today" and the dispatch board ---------------------------------------------------------------


def test_what_is_made_to_order_is_not_late_before_its_day(bazaar: Bazaar, db: DbSession) -> None:
    listing = make_listing(
        bazaar.a, bazaar.a_id, _category(bazaar), quantity=0, made_to_order_days=5
    )
    buyer, address = bazaar.buyer()
    buyer.put(f"/cart/items/{listing['offer_id']}", json={"quantity": 1, "note": "In green"})
    choices = [{"store_slug": "alpha", "method": "seller_rider"}]
    quote = buyer.post("/checkout/quote", json={"address_id": address, "deliveries": choices})
    placed = buyer.post(
        "/checkout",
        json={
            "address_id": address, "deliveries": choices, "payment_method": "cash",
            "expected_total_santim": quote.json()["grand_total_santim"],
            "idempotency_key": "d170-made-to-order",
        },
    ).json()  # fmt: skip
    part = placed["seller_orders"][0]["id"]
    ready = service._now().astimezone(service.ADDIS_ABABA).date() + timedelta(days=5)
    accepted = bazaar.a.post(
        f"/seller/{bazaar.a_id}/orders/{part}/confirm", json={"ready_by": ready.isoformat()}
    )
    assert accepted.status_code == 200, accepted.text

    def staff_see() -> tuple[int, bool]:
        waiting = {w["key"]: w["count"] for w in bazaar.staff.get("/admin/today").json()["waiting"]}
        (row,) = bazaar.staff.get("/admin/dispatch-board").json()
        return waiting.get("dispatch", 0), row["late"]

    def accepted_ago(days: int, ready_by: date) -> None:
        db.execute(
            update(SellerOrder)
            .where(SellerOrder.id == part)
            .values(confirmed_at=datetime.now(UTC) - timedelta(days=days), ready_by=ready_by)
        )
        db.commit()

    accepted_ago(2, ready - timedelta(days=2))
    assert staff_see() == (0, False)
    # Its day is over, and it is still not packed: now somebody asks the shop.
    accepted_ago(7, ready - timedelta(days=6))
    assert staff_see() == (1, True)


# -- Telegram is away for hours -------------------------------------------------------------------


class _Telegram:
    """Takes nothing until it is back."""

    provider = "stand-in"
    away = True
    calls = 0
    got: ClassVar[list[tuple[int, str]]] = []
    # Of this news the first answer is lost: it may have gone out.
    lost: ClassVar[list[str]] = []

    def send(self, *, telegram_id: int, template: str, **_: Any) -> None:
        type(self).calls += 1
        if template in self.lost:
            self.lost.remove(template)
            raise PushSendError(PushErrorCode.TIMEOUT, status=PushStatus.UNKNOWN)
        if self.away:
            raise PushSendError(PushErrorCode.CONNECTION_FAILED)
        self.got.append((telegram_id, template))


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> type[_Telegram]:
    from markx.kept import news

    _Telegram.away, _Telegram.calls, _Telegram.got, _Telegram.lost = True, 0, [], []
    for module in (outbox, news):
        monkeypatch.setattr(module, "get_push_sender", _Telegram)
    return _Telegram


def _hours_go_by(db: DbSession, hours: float) -> None:
    """The worker comes every ten minutes. What is written down moves back instead of the clock."""
    for _ in range(int(hours * 6)):
        db.execute(text("update outbox set run_after = run_after - interval '10 minutes'"))
        for table in ("notifications", "kept_order_news"):
            db.execute(text(f"update {table} set created_at = created_at - interval '10 minutes'"))
        for table in ("notification_deliveries", "kept_order_news"):
            db.execute(text(f"update {table} set updated_at = updated_at - interval '10 minutes'"))
        db.commit()
        assert outbox.drain(limit=None).failed == 0


def test_whoever_has_only_telegram_hears_of_it_when_telegram_is_back(
    bazaar: Bazaar, db: DbSession, telegram: type[_Telegram]
) -> None:
    sent = Sent(bazaar, db)
    buyer = db.scalar(select(User).where(User.phone == "+251911555001"))
    assert buyer is not None
    _set(db, "0911555001", telegram_id=7_001)
    outbox.drain(limit=None)
    _hours_go_by(db, 5)
    assert telegram.got == []
    # Not each of them asks again and again whether Telegram is back.
    assert telegram.calls < 60
    # Meanwhile it was handed over: that it is on its way is no news any more.
    code = sent.part()["handover_code"]
    assert bazaar.a.post(f"{sent.shop}/handover", json={"code": code}).status_code == 200
    telegram.away = False
    _hours_go_by(db, 1)
    told = [template for person, template in telegram.got if person == 7_001]
    assert "order.delivered" in told
    assert not {"order.ready", "order.out_for_delivery"} & set(told)
    assert len(told) == len(set(told))
    _hours_go_by(db, 1)
    assert [template for person, template in telegram.got if person == 7_001] == told


def test_after_a_day_it_is_given_up_and_says_so(
    bazaar: Bazaar, db: DbSession, telegram: type[_Telegram]
) -> None:
    Sent(bazaar, db)
    _set(db, "0911555001", telegram_id=7_001)
    outbox.drain(limit=None)

    def stands() -> list[tuple[str, str | None]]:
        db.rollback()
        rows = db.execute(
            select(NotificationDelivery.status, NotificationDelivery.reason)
            .join(Notification, Notification.id == NotificationDelivery.notification_id)
            .where(
                NotificationDelivery.channel == "telegram",
                Notification.template == "order.out_for_delivery",
            )
        ).all()
        return [(status, reason) for status, reason in rows]

    _hours_go_by(db, 20)
    assert stands() == [("retrying", "connection_failed")]
    _hours_go_by(db, 5)
    assert stands() == [("failed", "connection_failed")]


def test_what_may_have_gone_out_is_not_told_once_more_hours_later(
    bazaar: Bazaar, db: DbSession, telegram: type[_Telegram]
) -> None:
    telegram.lost = ["order.out_for_delivery"]
    Sent(bazaar, db)
    _set(db, "0911555001", telegram_id=7_001)
    outbox.drain(limit=None)
    _hours_go_by(db, 5)
    assert telegram.lost == []
    telegram.away = False
    _hours_go_by(db, 1)
    assert "order.out_for_delivery" not in [t for person, t in telegram.got if person == 7_001]


def test_what_waits_for_telegram_is_no_broken_worker(
    bazaar: Bazaar, db: DbSession, telegram: type[_Telegram]
) -> None:
    Sent(bazaar, db)
    _set(db, "0911555001", telegram_id=7_001)
    outbox.drain(limit=None)
    _hours_go_by(db, 5)
    waits = select(NotificationDelivery.status).where(NotificationDelivery.status == "retrying")
    assert db.scalars(waits).all()
    assert checks.stale_notification_deliveries(db, datetime.now(UTC)) == []
    # One that stands like this long after its day is a fault all the same.
    assert checks.stale_notification_deliveries(db, datetime.now(UTC) + timedelta(days=2))


def test_a_guest_who_keeps_the_order_in_telegram_alone_hears_of_it_too(
    bazaar: Bazaar, db: DbSession, telegram: type[_Telegram]
) -> None:
    kept = Kept(bazaar, db)
    kept.start()
    kept.shop("confirm")
    Sent(bazaar, db)
    _set(db, "0911555001", telegram_id=7_001)
    outbox.drain(limit=None)
    _hours_go_by(db, 3)
    db.rollback()
    assert set(db.scalars(select(KeptOrderNews.status))) == {"pending"}
    # Only one message at a time finds out whether Telegram is back, of accounts and guests.
    before = telegram.calls
    _hours_go_by(db, 1)
    assert telegram.calls - before <= 7
    telegram.away = False
    _hours_go_by(db, 0.5)
    assert [t for person, t in telegram.got if person == TG] == ["order.seller_confirmed"]


# -- MarkX's bill, by email -----------------------------------------------------------------------


@pytest.mark.usefixtures("email_on")
def test_a_shop_without_telegram_hears_of_its_bill_by_email(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    from markx.billing import service as billing

    complete_sale(bazaar, db)
    say_where_shops_pay(db)
    _set(db, A_PHONE, "shop@example.com")
    outbox.drain(limit=None)
    outbox.drain(limit=None)
    before = len(mail_server.taken)
    now = datetime.now(UTC)
    month = billing.next_month(billing.month_of(now))
    assert billing.prepare_monthly_bills(db, datetime.combine(month, datetime.min.time(), UTC) + timedelta(days=1)) == 1  # fmt: skip
    db.commit()
    bill = db.scalar(select(SellerBill))
    assert bill is not None
    route = f"/admin/bills/{bill.id}"

    def letters() -> list[str]:
        for _ in range(2):
            assert outbox.drain(limit=None).failed == 0
        new = mail_server.taken[before + len(seen) :]
        assert all(one.recipient == "shop@example.com" for one in new)
        for one in new:
            assert f"/en/seller/{bazaar.a_id}/bills/{bill.id}" in one.part("html")
        return [str(one.message["Subject"]) for one in new]

    seen: list[str] = []
    assert bazaar.staff.post(f"{route}/send").status_code == 200
    seen += (new := letters())
    assert new == [f"{BRAND}: Your {BRAND} bill for the month is ready"]
    for days, subject in (
        (14, f"{BRAND}: Your {BRAND} bill is due today"),
        (21, f"{BRAND}: Your shop's new orders are paused: a bill is unpaid"),
    ):
        billing.remind_and_pause(db, now + timedelta(days=days, minutes=5))
        db.commit()
        seen += (new := letters())
        assert new == [subject]
    assert bazaar.staff.post(f"{route}/paid", json={"method": "telebirr"}).status_code == 200
    # That it is written down, and that the shop sells again (D-175): one letter (D-187).
    assert letters() == [f"{BRAND}: Your payment is recorded, and your shop takes new orders again"]
