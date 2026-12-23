"""A guest who loads the page again after ordering finds the link to the order
again, on the same phone, in the same tab, for half an hour (D-128, PROVISIONAL
P-128-3). The link is all a guest has (C-07, D-108): MarkX cannot send it.

It takes two things together: the browser's cart cookie, which no script can
read, and the key the order was placed with, which only the tab that placed it
keeps. Whoever has one of them alone, as the next person on a shared phone,
gets one and the same "not found".

Each test fails on the code before D-128, which had no such way.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.orders import service
from markx.orders.models import Order, SellerOrder
from tests.api.test_d108_guest_checkout import _place, _split, _stored, _track, _visitor
from tests.api.test_d109_guest_cancel import _cancel
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, make_offer, make_seller, new_idempotency_key


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _again(client: ApiClient, key: str) -> Any:
    return client.post("/checkout/guest/again", json={"idempotency_key": key})


def _ordered(bazaar: Bazaar, ip: str = "203.0.113.10") -> tuple[ApiClient, str, dict[str, Any]]:
    visitor, key = _visitor(ip), new_idempotency_key()
    add_to_cart(visitor, bazaar.a128["id"], 1)
    placed = _place(visitor, bazaar, key=key)
    assert placed.status_code == 201, placed.text
    return visitor, key, dict(placed.json())


def _not_found(response: Any) -> bool:
    return (response.status_code, error_code(response)) == (404, "order_not_found")


def test_the_same_tab_finds_its_order_again_for_half_an_hour(bazaar: Bazaar, db: DbSession) -> None:
    visitor, key, placed = _ordered(bazaar)
    again = _again(visitor, key)
    assert again.status_code == 200, again.text
    assert again.headers["cache-control"] == "no-store"
    assert again.json()["order_code"] == placed["order_code"]
    # A link that works, to the same order, and nothing else about it.
    assert set(again.json()) == {"order_code", "tracking_path", "tracking_expires_at"}
    assert _split(again.json()["tracking_path"])[0] == _split(placed["tracking_path"])[0]
    assert _track(again.json()["tracking_path"])["code"] == placed["order_code"]

    def placed_ago(minutes: int) -> None:
        when = text(f"now() - interval '{minutes} minutes'")
        db.execute(update(Order).where(Order.code == placed["order_code"]).values(created_at=when))
        db.commit()

    assert timedelta(minutes=30) == service.GUEST_LINK_AGAIN
    placed_ago(29)
    assert _again(visitor, key).status_code == 200
    placed_ago(31)
    assert _not_found(_again(visitor, key))
    # The link itself works on, for whoever has saved it.
    assert _track(placed["tracking_path"])["code"] == placed["order_code"]


def test_an_answer_that_was_lost_leaves_the_guest_with_the_order_all_the_same(
    bazaar: Bazaar, db: DbSession
) -> None:
    """The order arrived and its answer did not; the guest loads the page
    again. Their cart is empty, and the tab still knows the key."""
    visitor, key, placed = _ordered(bazaar)
    assert visitor.get("/cart").json()["line_count"] == 0
    assert _again(visitor, key).json()["order_code"] == placed["order_code"]
    # One that never arrived is not there, and may be placed.
    lost = new_idempotency_key()
    assert _not_found(_again(visitor, lost))


def test_on_a_shared_phone_neither_the_browser_nor_the_key_alone_opens_anything(
    bazaar: Bazaar, db: DbSession
) -> None:
    visitor, key, placed = _ordered(bazaar)
    # The next person on the same phone, in a tab of their own: the same
    # browser, and no key.
    assert _not_found(_again(visitor, new_idempotency_key()))
    # Somebody who has the key, on another phone: with a cart, and with none.
    other = _visitor("203.0.113.11")
    assert _not_found(_again(other, key))
    add_to_cart(other, bazaar.a128["id"], 1)
    assert _not_found(_again(other, key))
    # Somebody signs in on the phone: nothing of the guest's is shown to them,
    # and once their cart is opened, which takes in the visitor's, there is no
    # way back to the guest's order from this browser at all.
    visitor.sign_in("0911000777")
    signed_in = _again(visitor, key)
    assert (signed_in.status_code, error_code(signed_in)) == (409, "guest_checkout_signed_in")
    assert visitor.get("/cart").status_code == 200
    assert visitor.post("/auth/sign-out").status_code == 200
    assert _not_found(_again(visitor, key))
    assert _stored(db, placed["order_code"]).guest_phone is not None


def test_an_order_the_guest_has_cancelled_is_not_shown_as_placed_again(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Two shops: while one part goes on the order is found; once both are
    cancelled the page is there for the next order."""
    gamma, gamma_id = make_seller(bazaar.staff, "0911000033", tin="0000000303", trade_name="Gamma")
    offer = make_offer(gamma, gamma_id, bazaar.v128, price_santim=1_700_000, quantity=3)
    visitor, key = _visitor(), new_idempotency_key()
    add_to_cart(visitor, bazaar.a128["id"], 1)
    add_to_cart(visitor, offer["id"], 1)
    placed = _place(visitor, bazaar, {"alpha": "seller_rider", "gamma": "seller_rider"}, key=key)
    assert placed.status_code == 201, placed.text
    path = placed.json()["tracking_path"]
    order = _stored(db, placed.json()["order_code"])
    parts = db.scalars(select(SellerOrder.id).where(SellerOrder.order_id == order.id)).all()
    assert len(parts) == 2
    assert _cancel(path, parts[0]).status_code == 200
    assert _again(visitor, key).json()["order_code"] == placed.json()["order_code"]
    assert _cancel(path, parts[1]).status_code == 200
    assert _not_found(_again(visitor, key))
    assert _track(path)["code"] == placed.json()["order_code"]  # the saved link works on


def test_an_accounts_own_order_is_never_found_this_way(bazaar: Bazaar, db: DbSession) -> None:
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], 1)
    key = new_idempotency_key()
    quote = buyer.post(
        "/checkout/quote",
        json={
            "address_id": address_id,
            "deliveries": [{"store_slug": "alpha", "method": "seller_rider"}],
        },
    )
    assert quote.status_code == 200, quote.text
    placed = buyer.post(
        "/checkout",
        json={
            "address_id": address_id,
            "deliveries": [{"store_slug": "alpha", "method": "seller_rider"}],
            "payment_method": "cash",
            "expected_total_santim": quote.json()["grand_total_santim"],
            "idempotency_key": key,
        },
    )
    assert placed.status_code == 201, placed.text
    assert error_code(_again(buyer, key)) == "guest_checkout_signed_in"
    assert buyer.post("/auth/sign-out").status_code == 200
    assert _not_found(_again(buyer, key))
    assert _again(buyer, "short").status_code == 422
