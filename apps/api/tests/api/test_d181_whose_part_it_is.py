"""An order from two shops: a message about one part says whose it is (D-181).

One part is handed over while the other is on a bus for days. "Your order was delivered" would be said
of goods that are still on their way, so every message to the buyer about one of the parts names its
shop: in Telegram, by email and on the page. Every test here fails before D-181.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.kept import news as kept_news
from markx.notifications import texts
from markx.notifications.push import read_dev_push_outbox
from markx.orders.models import KeptOrderNews, Order
from tests.api.test_d166_news_reach_whoever_has_no_telegram import _set, _work
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.factories import add_to_cart, checkout
from tests.standins.smtp import SmtpStandIn

PHONE, MAIL = "0911555090", "buyer@example.com"
ALPHA = "This is about the part of Alpha. This order has parts from other shops too."


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    made = Bazaar(db)
    _work()  # what the shops were told while they opened
    return made


def _order(bazaar: Bazaar, *offers: tuple[dict[str, Any], str, str]) -> tuple[ApiClient, Any]:
    buyer, address_id = bazaar.buyer(PHONE)
    for offer, _, _ in offers:
        add_to_cart(buyer, offer["id"])
    placed = checkout(buyer, address_id, {slug: method for _, slug, method in offers})
    assert placed.status_code == 201, placed.text
    return buyer, placed.json()


def _confirm(bazaar: Bazaar, order: Any) -> None:
    (part,) = [one["id"] for one in order["seller_orders"] if one["store_slug"] == "alpha"]
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part}/confirm").status_code == 200


def _on_the_page(buyer: ApiClient, template: str) -> dict[str, Any]:
    (one,) = [m for m in buyer.get("/me/notifications").json() if m["template"] == template]
    return dict(one["params"])


BOTH = (("a128", "alpha", "seller_rider"), ("b128", "beta", "shop_collection"))


def test_telegram_and_the_page_name_the_shop_of_the_part(bazaar: Bazaar, db: DbSession) -> None:
    buyer, order = _order(bazaar, *((getattr(bazaar, o), s, m) for o, s, m in BOTH))
    _set(db, PHONE, telegram_id=502)
    _confirm(bazaar, order)
    _work()
    sent = [m for m in read_dev_push_outbox() if m["telegram_id"] == 502]
    (said,) = [m for m in sent if m["template"] == "order.seller_confirmed"]
    assert said["params"][texts.PART_PARAM] == "Alpha"
    words = texts.render_telegram(said["template"], said["params"], "en")
    assert words.endswith("\n" + ALPHA)
    assert "ስለ Alpha ክፍል" in texts.render_telegram(said["template"], said["params"], "am")
    assert _on_the_page(buyer, "order.seller_confirmed")[texts.PART_PARAM] == "Alpha"
    # What is said of the whole order, and what a shop reads, names nobody.
    assert texts.PART_PARAM not in _on_the_page(buyer, "order.placed")
    (shops,) = [
        m for m in bazaar.a.get("/me/notifications").json()
        if m["template"] == "order.placed_for_seller"
    ]  # fmt: skip
    assert texts.PART_PARAM not in shops["params"]


def test_so_does_the_email(bazaar: Bazaar, db: DbSession, email_on: SmtpStandIn) -> None:
    _, order = _order(bazaar, *((getattr(bazaar, o), s, m) for o, s, m in BOTH))
    _set(db, PHONE, MAIL)
    _confirm(bazaar, order)
    _work()
    mine = [" ".join(m.part("plain").split()) for m in email_on.taken if m.recipient == MAIL]
    # The one that the order was placed is about all of it.
    assert [ALPHA in words for words in mine] == [False, True]


def test_so_does_the_news_of_an_order_without_an_account(bazaar: Bazaar, db: DbSession) -> None:
    _, order = _order(bazaar, *((getattr(bazaar, o), s, m) for o, s, m in BOTH))
    whole = db.get_one(Order, uuid.UUID(order["id"]))
    for part, name in zip(order["seller_orders"], ("Alpha", "Beta"), strict=True):
        assert part["store_slug"] == name.lower()
        news = KeptOrderNews(
            template="order.seller_confirmed", seller_order_id=uuid.UUID(part["id"])
        )
        assert kept_news._params(db, news, whole)[texts.PART_PARAM] == name


def test_an_order_from_one_shop_says_nothing_of_it(bazaar: Bazaar, db: DbSession) -> None:
    buyer, order = _order(bazaar, (bazaar.a128, "alpha", "seller_rider"))
    _set(db, PHONE, telegram_id=502)
    _confirm(bazaar, order)
    _work()
    (said,) = [m for m in read_dev_push_outbox() if m["template"] == "order.seller_confirmed"]
    assert texts.PART_PARAM not in said["params"]
    assert texts.PART_PARAM not in _on_the_page(buyer, "order.seller_confirmed")
