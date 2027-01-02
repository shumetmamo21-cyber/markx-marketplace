"""D-212: what the last check with all parts together found. Every test here fails on the code before."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.core import settings_store
from markx.notifications import order_email_texts, texts
from markx.ops import staff_news
from markx.ops.models import StaffEvent, StaffNotice, StaffNoticeEvent, StaffNoticeKind
from markx.ops.waiting import WORKER_QUIET
from markx.orders import when_sent
from markx.orders.models import SellerOrder
from markx.telegram_bot.service import offer_ref
from markx.worker.models import ScheduledJob
from tests.api.test_d176_goods_that_are_wrong import _report
from tests.api.test_d209_sizes_and_colours import _ids, shoes
from tests.api.test_disputes import Delivered
from tests.api.test_telegram_bot import _buttons, _connect, _press, _say
from tests.bazaar import A_PHONE, Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient
from tests.factories import add_to_cart, checkout

OWNER = 72_120_001


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    market = Bazaar(db, stock=3)
    _connect(db, A_PHONE, OWNER, "en")
    return market


def _told_of(db: DbSession, event: StaffEvent) -> int:
    """How many lines a message with this event has now."""
    user_id = db.scalars(select(User.id).limit(1)).one()
    notice = StaffNotice(user_id=user_id, kind=StaffNoticeKind.ORDER, day=datetime.now(UTC).date())
    db.add(notice)
    db.flush()
    db.add(StaffNoticeEvent(notice_id=notice.id, event_id=event.id, user_id=user_id))
    db.flush()
    lines = len(staff_news._of_orders(db, notice.id, datetime.now(UTC)))
    db.execute(delete(StaffNoticeEvent).where(StaffNoticeEvent.notice_id == notice.id))
    return lines


def _ordered(bazaar: Bazaar, db: DbSession, offer_id: str) -> SellerOrder:
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, offer_id)
    answer = checkout(buyer, address, {"alpha": "seller_rider"})
    assert answer.status_code == 201, answer.text
    db.rollback()
    return db.scalars(select(SellerOrder).order_by(SellerOrder.id.desc()).limit(1)).one()


# -- a new order says until when ------------------------------------------------------------------------


@pytest.mark.parametrize("template", sorted(texts.ASKS_THE_SHOP))
def test_a_shop_reads_until_when_it_may_answer(
    bazaar: Bazaar, db: DbSession, template: str
) -> None:
    part = _ordered(bazaar, db, bazaar.a128["id"])
    params = {
        "order_code": "MX-AAAAAA",
        "seller_id": str(part.seller_id),
        "seller_order_id": str(part.id),
    }
    until = texts.moment_in_words(part.response_deadline, "en")
    now = part.response_deadline - timedelta(minutes=5)
    filled = when_sent.as_it_is_now(db, template, params, now)
    assert filled is not None
    assert f"Answer until {until}." in texts.render_telegram(template, filled, "en")
    assert f"Answer until {until}." in order_email_texts._lines(template, filled, "en")
    am = texts.moment_in_words(part.response_deadline, "am")
    assert f"እስከ {am} መልስ ይስጡ።" in texts.render_telegram(template, filled, "am")
    # Once it is over, or answered, no time is promised.
    late = when_sent.as_it_is_now(db, template, params, part.response_deadline)
    assert late is None or "Answer until" not in texts.render_telegram(template, late, "en")


# -- the bot ---------------------------------------------------------------------------------------------


def test_out_of_stock_can_be_said_of_the_goods_too(bazaar: Bazaar, db: DbSession) -> None:
    offer_id = bazaar.a128["id"]
    other = _ordered(bazaar, db, offer_id)  # one piece waits for somebody else
    part = _ordered(bazaar, db, offer_id)
    said = _press(OWNER, f"dr:0:{part.id.hex}")
    assert "It is still for sale." in said["text"]
    button = f"n:{offer_id.replace('-', '')}"
    assert _buttons(said["reply_markup"])[0] == button
    assert stock(db, offer_id) == (3, 1)
    done = _press(OWNER, button)
    assert "1 in the shop, 1 of them kept for orders, 0 free to sell" in done["text"]
    # It says of what, in a message of its own: the buttons for other goods of that order stay.
    assert done["method"] == "sendMessage"
    assert done["text"].splitlines()[0].startswith("Samsung Galaxy A16")
    assert stock(db, offer_id) == (1, 1)
    assert other.status == "placed"
    assert_stock_is_consistent(db)
    # Another reason says nothing about the goods.
    third = _ordered(bazaar, db, bazaar.a256["id"])
    assert "still for sale" not in _press(OWNER, f"dr:1:{third.id.hex}")["text"]


def test_a_price_that_lost_two_zeros_is_asked_about(bazaar: Bazaar, db: DbSession) -> None:
    offer_id = bazaar.a128["id"]
    ref = offer_ref(uuid.UUID(offer_id))

    def price() -> int:
        offers = bazaar.a.get(f"/seller/{bazaar.a_id}/offers?lang=en").json()
        return next(int(one["price_santim"]) for one in offers if one["id"] == offer_id)

    before = price()
    asked = _say(OWNER, f"/price {ref} 185")
    assert "less than half of it. Nothing has changed yet." in asked["text"]
    assert price() == before
    (yes,) = _buttons(asked["reply_markup"])
    # The right price was sent meanwhile: the old question does nothing any more.
    _say(OWNER, f"/price {ref} {before // 100 + 100}")
    assert "so nothing has changed" in _press(OWNER, yes)["text"]
    assert price() == before + 10_000
    (yes,) = _buttons(_say(OWNER, f"/price {ref} 185")["reply_markup"])
    assert "the price is now ETB 185." in _press(OWNER, yes)["text"]
    assert price() == 18_500
    # A little less, or more, needs no question.
    assert "is now ETB 100." in _say(OWNER, f"/price {ref} 100")["text"]
    assert "is now ETB 9,000." in _say(OWNER, f"/price {ref} 9000")["text"]


def test_sizes_that_cost_more_are_named(bazaar: Bazaar, db: DbSession) -> None:
    product = shoes(bazaar)
    its = _ids(product)
    path = f"/seller/{bazaar.a_id}/listings/{product['product_id']}/choices"
    listing = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{product['product_id']}?lang=en").json()
    all_of_it = listing["price_santim"]
    answer = bazaar.a.put(path, json={
        "differs_in": [{"kind": "size"}],
        "choices": [
            {"words": ["40"], "quantity": 2}, {"words": ["41"], "quantity": 1},
            {"words": ["42"], "quantity": 1, "price_santim": all_of_it + 50_000},
        ],
    })  # fmt: skip
    assert answer.status_code == 200, answer.text
    line = next(
        one for one in _say(OWNER, "/offers")["text"].splitlines() if "Walking shoes" in one
    )
    assert f"from ETB {all_of_it // 100:,}," in line
    ref = offer_ref(uuid.UUID(its["40"]))
    said = _say(OWNER, f"/price {ref} {all_of_it // 100 - 100}")["text"]
    assert "These keep their own price:" in said
    assert f"42 {(all_of_it + 50_000) // 100:,}" in said


def test_nothing_is_still_for_sale_that_is_not(bazaar: Bazaar, db: DbSession) -> None:
    offer_id = bazaar.a128["id"]
    part = _ordered(bazaar, db, offer_id)
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/offers/{offer_id}/pause").status_code == 200
    said = _press(OWNER, f"dr:0:{part.id.hex}")
    assert "still for sale" not in said["text"]
    assert not any(one.startswith("n:") for one in _buttons(said["reply_markup"]))


def test_an_order_whose_time_has_passed_does_not_wait(bazaar: Bazaar, db: DbSession) -> None:
    part = _ordered(bazaar, db, bazaar.a128["id"])
    assert "waiting for your answer" in _press(OWNER, f"o:{part.id.hex}")["text"]
    db.execute(
        update(SellerOrder).values(response_deadline=datetime.now(UTC) - timedelta(seconds=5))
    )
    db.commit()
    said = _press(OWNER, f"o:{part.id.hex}")["text"]
    assert "the time to answer has passed" in said
    assert "waiting for your answer" not in said


# -- whom the limit of a first order holds --------------------------------------------------------------------


def test_an_account_says_itself_whether_it_has_the_limits_of_a_new_buyer(
    bazaar: Bazaar, db: DbSession
) -> None:
    """As `place_order` asks it: a confirmed number alone is not enough while the account is young."""
    buyer, _ = bazaar.buyer()

    def limited() -> bool:
        return bool(buyer.get("/me").json()["limited_as_new"])

    assert limited() is False  # these tests begin with no days at all
    settings_store.set_setting(db, "risk.new_account_days", 30)
    db.commit()
    assert limited() is True
    by_email = ApiClient()
    made = by_email.post(
        "/auth/email/register",
        json={"name": "Sara", "email": "sara@example.com", "password": "a made-up long one 7"},
    )
    assert made.status_code == 201, made.text
    settings_store.set_setting(db, "risk.new_account_days", 0)
    db.commit()
    assert limited() is False
    assert by_email.get("/me").json()["limited_as_new"] is True


# -- what the founder sees ---------------------------------------------------------------------------------


def test_the_founder_hears_of_a_problem_and_sees_how_many_are_open(
    bazaar: Bazaar, db: DbSession
) -> None:
    def settled() -> int:
        return int(bazaar.staff.get("/admin/today").json()["being_settled"])

    d = Delivered(bazaar)
    assert settled() == 0
    item = d.part()["items"][0]["id"]
    assert _report(d, wish="part_back", goods={item: 1}).status_code == 200
    db.rollback()
    assert db.scalar(select(StaffEvent.kind).where(StaffEvent.kind == "order_problem"))
    assert settled() == 1
    # What is settled by the morning is no news then.
    event = db.scalars(select(StaffEvent).where(StaffEvent.kind == "order_problem")).one()
    for still, told in (("disputed", 1), ("completed", 0)):
        part = db.get_one(SellerOrder, event.seller_order_id)
        part.status = still
        db.flush()
        assert _told_of(db, event) == told
    db.rollback()
    # One that staff have to decide stands in their list, and is not told twice.
    assert not db.scalar(select(StaffEvent.kind).where(StaffEvent.kind == "problem_reported"))


def test_today_says_when_nothing_is_done_any_more(bazaar: Bazaar, db: DbSession) -> None:
    def quiet() -> Any:
        return bazaar.staff.get("/admin/today").json()["worker_quiet_since"]

    db.execute(delete(ScheduledJob))
    db.add(ScheduledJob(name="orders.expire_unanswered", last_succeeded_at=datetime.now(UTC)))
    db.commit()
    assert quiet() is None
    long_ago = datetime.now(UTC) - WORKER_QUIET - timedelta(minutes=1)
    db.execute(update(ScheduledJob).values(last_succeeded_at=long_ago))
    db.commit()
    assert datetime.fromisoformat(quiet()) == long_ago
