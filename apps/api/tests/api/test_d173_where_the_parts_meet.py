"""D-173: what the last check of D-169 to D-174 found where one part meets another. All here fails
before D-173, but the case that goods stay for the first 30 days."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.admin import service as admin
from markx.offers import reminders
from markx.offers import service as offers
from markx.offers.models import Offer
from markx.orders.models import SellerOrder
from markx.questions import service as questions
from markx.sellers import opening
from markx.sellers.models import Seller
from markx.worker import outbox
from tests.api.test_d167_a_guest_keeps_the_order import Kept, _mails, _work
from tests.api.test_d171_open_closed_away import _alpha, _away, _order, _pass, _say, _week
from tests.api.test_d172_ask_the_shop import _asked, _older
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.factories import add_to_cart, make_offer, make_product
from tests.standins.smtp import SmtpStandIn


@pytest.fixture
def bazaar(db: DbSession, telegram_linking: Any) -> Bazaar:
    made = Bazaar(db, stock=60)
    outbox.drain(limit=None)
    return made


def _to_call(bazaar: Bazaar) -> list[dict[str, Any]]:
    return list(bazaar.staff.get("/admin/offers/shops-to-call").json()["shops"])


# -- away, and old prices ---------------------------------------------------------------------------


@pytest.mark.parametrize("days", [20, 45])
def test_goods_of_a_shop_that_markx_has_as_away_do_not_stay_for_ever(
    bazaar: Bazaar, db: DbSession, days: int
) -> None:
    now = datetime.now(UTC)
    db.execute(
        update(Seller).where(Seller.id == bazaar.a_id)
        .values(away_since=now - timedelta(days=days), away_by="markx")
    )  # fmt: skip
    db.execute(update(Offer).values(price_confirmed_at=now - timedelta(days=60)))
    db.commit()
    for ahead in range(9):
        moment = now + timedelta(days=ahead)
        offers.mark_stale_offers(db, now=moment)
        reminders.send_price_reminders(db, moment.replace(hour=9))
        db.commit()
    of_shop = dict(db.execute(select(Offer.seller_id, Offer.status)).all())
    assert of_shop[uuid.UUID(bazaar.a_id)] == ("stale" if days > 30 else "active")


# -- three in a row, of a shop that never said its hours ----------------------------------------------


def test_one_day_without_an_answer_is_a_day_of_rest_perhaps(bazaar: Bazaar, db: DbSession) -> None:
    _pass(bazaar, db, 4)
    assert _alpha(bazaar)["takes_orders"] is True
    # Nor when one was placed on the evening before: its answer was due on that same day.
    last = db.scalars(select(SellerOrder.created_at).order_by(SellerOrder.created_at)).all()[-1]
    db.execute(
        update(SellerOrder)
        .where(SellerOrder.created_at < last)
        .values(created_at=SellerOrder.created_at - timedelta(days=1))
    )
    db.commit()
    opening.send_away(db, datetime.now(UTC))
    db.commit()
    assert _alpha(bazaar)["takes_orders"] is True
    # Two days of it are more than that.
    db.execute(
        update(SellerOrder)
        .where(SellerOrder.created_at < last)
        .values(response_deadline=SellerOrder.response_deadline - timedelta(days=1))
    )
    db.commit()
    opening.send_away(db, datetime.now(UTC))
    db.commit()
    assert _alpha(bazaar)["takes_orders"] is False


# -- "Order again" ---------------------------------------------------------------------------------


def test_order_again_says_that_the_shop_is_away(bazaar: Bazaar) -> None:
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    order = _order(buyer, address)
    part = order["seller_orders"][0]["id"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm").status_code == 200
    assert _away(bazaar, 5).status_code == 200
    again = buyer.post(f"/me/orders/{order['id']}/reorder").json()
    assert [one["reason"] for one in again["missing"]] == ["shop_takes_no_orders"]


# -- a search with words ----------------------------------------------------------------------------


def test_with_words_too_what_can_be_ordered_stands_first(bazaar: Bazaar) -> None:
    black = {"attribute_values": {"storage": "128gb", "colour": "black"}}
    made = {}
    for name, model, shop, shop_id in (
        ("Phone charger 20W", "SM-C1", bazaar.a, bazaar.a_id),
        ("የስልክ ቻርጀር", "SM-C2", bazaar.b, bazaar.b_id),
    ):
        made[name] = make_product(bazaar.staff, bazaar.catalog, name_en=name, model=model, slug=model.lower(), variants=[black])  # fmt: skip
        make_offer(shop, shop_id, made[name]["variants"][0]["id"], price_santim=90_000)
    outbox.drain(limit=None)

    def found() -> list[str]:
        page = ApiClient().get("/search", params={"q": "phone charger"}).json()["results"]
        return [one["slug"] for one in page]

    own, same = (made[name]["slug"] for name in made)
    assert found()[:2] == [own, same]
    assert _away(bazaar, 5).status_code == 200
    outbox.drain(limit=None)
    assert found()[:2] == [same, own]


@pytest.mark.parametrize(
    ("typed", "right", "other"),
    [("shoes for women", "Shoes for women", "Shoes for men"), ("iphone 13", "iPhone 13", "iPhone 11")],
)  # fmt: skip
def test_but_never_before_goods_that_have_more_of_what_was_typed(
    bazaar: Bazaar, typed: str, right: str, other: str
) -> None:
    black = {"attribute_values": {"storage": "128gb", "colour": "black"}}
    slugs = []
    for name, shop, shop_id in ((right, bazaar.a, bazaar.a_id), (other, bazaar.b, bazaar.b_id)):
        made = make_product(bazaar.staff, bazaar.catalog, name_en=name, model=name, variants=[black])  # fmt: skip
        make_offer(shop, shop_id, made["variants"][0]["id"], price_santim=90_000)
        slugs.append(made["slug"])
    assert _away(bazaar, 5).status_code == 200
    outbox.drain(limit=None)
    page = ApiClient().get("/search", params={"q": typed}).json()["results"]
    assert [one["slug"] for one in page][:2] == slugs


# -- questions --------------------------------------------------------------------------------------


def test_nobody_waits_for_an_answer_about_a_product_that_is_gone(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _ = bazaar.buyer()
    _older(db, _asked(bazaar, buyer), hours=30)
    assert len(_to_call(bazaar)) == 1
    db.execute(text("update products set status = 'archived'"))
    db.commit()
    assert _to_call(bazaar) == []
    noon = datetime.now(UTC).replace(hour=9, minute=0) + timedelta(days=1)
    assert questions.tell_who_waits(db, noon) == 0


def test_the_time_of_a_suspension_does_not_count(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    question = _asked(bazaar, buyer)
    reason = {"reason": "A test of what waits while a shop is suspended."}
    path = f"/admin/sellers/{bazaar.a_id}"
    assert bazaar.staff.post(f"{path}/suspend", json=reason).status_code == 200
    _older(db, question, days=9)
    assert bazaar.staff.post(f"{path}/reinstate", json=reason).status_code == 200
    assert _to_call(bazaar) == []
    db.execute(update(Seller).values(reinstated_at=datetime.now(UTC) - timedelta(hours=30)))
    db.commit()
    assert len(_to_call(bazaar)) == 1


# -- a guest, while the shop is closed ----------------------------------------------------------------


@pytest.mark.usefixtures("email_on")
def test_a_guest_hears_when_a_closed_shop_answers(
    bazaar: Bazaar, db: DbSession, mail_server: SmtpStandIn
) -> None:
    order = Kept(bazaar, db)
    _say(bazaar.a, bazaar.a_id, _week(0))  # closed today, open tomorrow from midnight on
    said = order.start()["text"]
    assert "The shop is closed now. It opens on " in said
    assert order.by_email("guest@example.com").status_code == 200
    _work()
    mail = _mails(mail_server, "guest@example.com")[-1]
    assert "The shop is closed now. It opens on " in mail.part("plain")
    # Open again, or answered, nothing is said of it.
    _say(bazaar.a, bazaar.a_id, _week())
    assert "closed" not in order.start()["text"]
    _say(bazaar.a, bazaar.a_id, _week(0))
    order.shop("confirm")
    assert "closed" not in order.start()["text"]


# -- the dispatch board ------------------------------------------------------------------------------


def test_the_promised_time_leaves_out_the_days_the_shop_is_closed(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    part = _order(buyer, address)["seller_orders"][0]["id"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm").status_code == 200
    (before,) = admin.dispatch_board(db, now=datetime.now(UTC), limit=9)
    _say(bazaar.a, bazaar.a_id, _week(1))
    db.rollback()
    (row,) = admin.dispatch_board(db, now=datetime.now(UTC), limit=9)
    assert row["promised_by"] == before["promised_by"] + timedelta(days=1)
