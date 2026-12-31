"""What the last check found (D-201): orders that waited while the machine was away, the bot's words for
digital orders, and pictures that a database from some minutes ago still counts on."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from sqlalchemy import select, update
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session as DbSession

from markx.catalog.models import ProductImage
from markx.core.config import get_config
from markx.core.storage import get_private_storage, get_public_storage
from markx.images import brought_back, copies
from markx.images import service as images
from markx.notifications.models import Notification
from markx.offers.models import InventoryReservation
from markx.orders.models import SellerOrder
from markx.sellers.models import Seller, Store
from markx.worker import jobs as scheduled
from markx.worker import runner
from markx.worker.models import ScheduledJob
from markx.worker.runner import run_once
from tests.api.test_d132_paying_for_a_digital_item import NUMBER, _digital, _say_paid
from tests.api.test_d132_paying_for_a_digital_item import Bought as BoughtItem
from tests.api.test_telegram_bot import A_PHONE, OWNER_TG, _buttons, _connect, _say
from tests.bazaar import Bazaar
from tests.factories import add_to_cart, checkout, image_bytes, make_listing, say_where_buyers_pay

NOON = datetime(2027, 3, 3, 9, 0, tzinfo=UTC)  # a Wednesday, twelve o'clock in Addis Ababa


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _an_order_that_waits(bazaar: Bazaar, db: DbSession, until: datetime) -> SellerOrder:
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.b128["id"])
    order = checkout(buyer, address, {"beta": "shop_collection"}).json()
    part = uuid.UUID(order["seller_orders"][0]["id"])
    db.execute(update(SellerOrder).where(SellerOrder.id == part).values(response_deadline=until))
    db.execute(update(InventoryReservation).values(expires_at=until))
    db.commit()
    found = db.get(SellerOrder, part)
    assert found is not None
    return found


def _last_job(db: DbSession, at: datetime) -> None:
    run_once(NOON - timedelta(days=30))  # every job has its row
    db.execute(update(ScheduledJob).values(last_succeeded_at=at, next_run_at=at))
    db.commit()


def test_after_an_outage_an_order_has_its_whole_time_again_and_its_stock_as_long(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _an_order_that_waits(bazaar, db, NOON - timedelta(minutes=5))
    _last_job(db, NOON - timedelta(minutes=27))
    assert scheduled.after_a_pause(NOON) == 1
    db.refresh(order)
    assert order.response_deadline == NOON + timedelta(minutes=30)
    held = db.scalar(select(InventoryReservation.expires_at))
    assert held == order.response_deadline
    # A second start gives nothing twice, and the first pass ends nothing.
    assert scheduled.after_a_pause(NOON + timedelta(minutes=1)) == 0
    run_once(NOON + timedelta(minutes=2))
    db.refresh(order)
    assert order.status == "placed"
    # Whoever still does not answer lets it expire, as ever.
    run_once(NOON + timedelta(minutes=31))
    db.refresh(order)
    assert order.status == "expired"


def test_a_deployment_is_no_outage_and_an_order_with_more_time_keeps_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _an_order_that_waits(bazaar, db, NOON + timedelta(hours=20))
    _last_job(db, NOON - timedelta(minutes=3))
    assert scheduled.after_a_pause(NOON) == 0
    _last_job(db, NOON - timedelta(hours=2))
    assert scheduled.after_a_pause(NOON) == 0
    db.refresh(order)
    assert order.response_deadline == NOON + timedelta(hours=20)


def test_a_shop_that_markx_set_to_away_and_one_that_was_reminded_before(
    bazaar: Bazaar, db: DbSession
) -> None:
    order = _an_order_that_waits(bazaar, db, NOON + timedelta(minutes=8))
    db.execute(update(SellerOrder).values(created_at=NOON - timedelta(minutes=22)))
    db.commit()
    _last_job(db, NOON)

    def reminders() -> int:
        db.rollback()
        told = db.scalars(select(Notification.template)).all()
        return told.count("order.approaching_response_deadline")

    run_once(NOON + timedelta(minutes=1))
    before = reminders()
    assert before > 0
    # Away without a day of return: the order that it has does not wait for that.
    db.execute(
        update(Seller)
        .where(Seller.id == order.seller_id)
        .values(away_since=NOON, back_on=None, away_by="markx")
    )
    db.execute(update(ScheduledJob).values(last_succeeded_at=NOON + timedelta(minutes=1)))
    db.commit()
    back = NOON + timedelta(minutes=41)
    assert scheduled.after_a_pause(back) == 1
    db.refresh(order)
    assert order.response_deadline == back + timedelta(minutes=30)
    db.execute(update(Seller).values(away_since=None, away_by=None))
    db.commit()
    for minutes in range(0, 30, 3):
        run_once(back + timedelta(minutes=minutes))
    assert reminders() == 2 * before


def test_the_worker_looks_before_its_first_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    done: list[str] = []
    stop = threading.Event()

    def away() -> int:
        done.append("looked")
        if len(done) <= 9:  # however long it takes
            raise OperationalError("select", {}, Exception("the database starts"))
        return 0

    def one_pass() -> runner.PassReport:
        done.append("pass")
        stop.set()
        return runner.PassReport(jobs=[], outbox=runner.outbox.DrainReport())

    monkeypatch.setattr(scheduled, "after_a_pause", away)
    monkeypatch.setattr(runner, "run_once", one_pass)
    monkeypatch.setattr(stop, "wait", lambda _seconds=None: stop.is_set())
    runner.run_forever(stop)
    assert done == ["looked"] * 10 + ["pass"]


def test_other_trouble_does_not_stop_the_worker_for_ever(monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    tries: list[str] = []

    def broken() -> int:
        tries.append("looked")
        raise RuntimeError("something else")

    def one_pass() -> runner.PassReport:
        stop.set()
        return runner.PassReport(jobs=[], outbox=runner.outbox.DrainReport())

    monkeypatch.setattr(scheduled, "after_a_pause", broken)
    monkeypatch.setattr(runner, "run_once", one_pass)
    monkeypatch.setattr(stop, "wait", lambda _seconds=None: stop.is_set())
    runner.run_forever(stop)
    assert (len(tries), stop.is_set()) == (6, True)


@pytest.mark.usefixtures("telegram_linking")
def test_the_bot_never_asks_a_shop_to_pack_a_digital_order(bazaar: Bazaar, db: DbSession) -> None:
    say_where_buyers_pay(bazaar.a, bazaar.a_id, NUMBER)
    bought = BoughtItem(bazaar, _digital(bazaar, "key")["offer_id"])
    _connect(db, A_PHONE, OWNER_TG)
    shown = _say(OWNER_TG, "/orders")
    assert "waiting for the buyer's payment" in shown["text"]
    assert "to pack" not in shown["text"]
    assert not [one for one in _buttons(shown.get("reply_markup")) if "ready" in one]
    assert _say_paid(bought).status_code == 200
    shown = _say(OWNER_TG, "/orders")
    assert "the buyer says it is paid" in shown["text"]
    assert not [one for one in _buttons(shown.get("reply_markup")) if "ready" in one]


def test_public_pictures_that_an_older_database_counts_on_are_made_again(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], photos=2)
    path = f"/seller/{bazaar.a_id}/store/logo"
    sent = bazaar.a.post(path, files={"file": ("l.png", image_bytes(), "image/png")})
    assert sent.status_code == 200, sent.text
    key = db.scalar(select(Store.logo_key).where(Store.seller_id == uuid.UUID(bazaar.a_id)))
    assert key is not None
    first, other = db.scalars(
        select(ProductImage).where(ProductImage.product_id == uuid.UUID(listing["product_id"]))
    ).all()
    public = get_public_storage()
    wanted = [images.thumb_key(first), images.main_key(first), f"{key}-256.webp"]
    before = [public.get(one) for one in wanted]
    # As the worker leaves them after the change that is lost: the logo in the private store, the
    # copies of the photo gone. The rows of this database know nothing of it.
    get_private_storage().put(copies.kept_logo_file(key), before[2], "image/webp")
    for one in wanted:
        public.delete(one)
    address = make_url(get_config().database_url).set(drivername="postgresql")
    with psycopg.connect(address.render_as_string(hide_password=False)) as conn:
        assert brought_back.make_again(conn) == (3, [])
        assert [public.get(one) for one in wanted] == before
        assert public.exists(images.main_key(other))
        assert brought_back.make_again(conn) == (0, [])
        # What has no private copy either is said, and stops nothing.
        public.delete(wanted[2])
        get_private_storage().delete(copies.kept_logo_file(key))
        assert brought_back.make_again(conn) == (0, [wanted[2]])
