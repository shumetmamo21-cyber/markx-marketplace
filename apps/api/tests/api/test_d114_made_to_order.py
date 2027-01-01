"""Made to order (D-114), through the real API.

The founder's rules (3 December 2026, part 2), each proven here:

* a shop lists an item made to order, with the days it needs and no stock
  count: buyers can always order it, and search counts it as available;
* the buyer adds a short note saying what they want (size, colour, text).
  It is required, kept on the order line exactly as written, and shown to
  the shop;
* the shop confirms the order with the day it will be ready, from today to
  90 days ahead, through the existing order flow, and the buyer sees that
  day. A ready day is given only for an item made to order;
* no stock is held for it. A part with an item made to order is overdue at
  the end of its ready day plus the usual fulfilment days, and is then
  cancelled like any other, its other items' stock returning;
* a guest orders it with a note too, and ordering again brings the note
  back.

Every test here fails on the code before D-114: the made-to-order offer,
the cart note, the order line's note and the ready day do not exist there.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from markx.core.db import session_scope
from markx.offers.models import InventoryReservation
from markx.orders import service
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import OrderItem
from markx.worker.runner import run_once
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, make_listing, new_idempotency_key

NOTE = "Brown leather, the initials S.B. on the front"
HOLD_DAYS = 14  # orders.fulfilment_hold_days, as MarkX ships it


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _wallet(bazaar: Bazaar, days: int = 7) -> dict[str, Any]:
    return make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="Custom leather wallet",
        description_en="Made for you, in the colour and with the letters you choose.",
        quantity=0, made_to_order_days=days,
    )  # fmt: skip


def _line(cart: dict[str, Any], offer_id: str) -> dict[str, Any]:
    return next(i for g in cart["groups"] for i in g["items"] if i["offer_id"] == offer_id)


def _today() -> Any:
    return datetime.now(ADDIS_ABABA).date()


def _confirm(bazaar: Bazaar, part_id: str, **body: Any) -> Any:
    return bazaar.a.post(
        f"/seller/{bazaar.a_id}/orders/{part_id}/confirm",
        json={k: v.isoformat() for k, v in body.items()} if body else None,
    )


def test_a_buyer_orders_it_with_a_note_and_the_shop_confirms_the_day_it_will_be_ready(
    bazaar: Bazaar, db: DbSession
) -> None:
    wallet = _wallet(bazaar)
    offer_id, slug = wallet["offer_id"], wallet["slug"]
    assert (wallet["made_to_order_days"], wallet["on_hand"]) == (7, 0)
    run_once(datetime.now(UTC), jobs=())  # the search documents
    visitor = ApiClient()
    # Always available: the shop makes it.
    (offer,) = visitor.get(f"/catalog/products/{slug}/offers").json()["offers"]
    assert (offer["in_stock"], offer["available"], offer["made_to_order_days"]) == (True, 5, 7)
    (card,) = [
        c for c in visitor.get("/search", params={"q": "leather wallet"}).json()["results"]
        if c["slug"] == slug
    ]  # fmt: skip
    assert (card["in_stock"], card["min_price_santim"]) == (True, 250_000)
    # The shop is never told it is running low on something it makes.
    mine = bazaar.a.get(f"/seller/{bazaar.a_id}/offers").json()
    listed = next(o for o in mine if o["id"] == offer_id)
    assert (listed["is_low_stock"], listed["is_own_listing"], listed["made_to_order_days"]) == (
        False, True, 7,
    )  # fmt: skip

    buyer, address_id = bazaar.buyer()
    # In the cart without a note: the cart says what is missing, and checkout refuses.
    cart = add_to_cart(buyer, offer_id, 1)
    line = _line(cart, offer_id)
    assert (line["problem"], line["note"], line["made_to_order_days"]) == (
        "buyer_note_required", None, 7,
    )  # fmt: skip
    quote = buyer.post(
        "/checkout/quote",
        json={"address_id": address_id,
              "deliveries": [{"store_slug": "alpha", "method": "seller_rider"}]},
    )  # fmt: skip
    assert quote.status_code == 422
    assert error_code(quote) == "buyer_note_required"
    assert quote.json()["error"]["details"] == {
        "offer_ids": [offer_id], "fields": [{"field": "note", "kind": "said"}],
    }  # fmt: skip
    # A note of at most 300 characters, on an item made to order only.
    too_long = buyer.put(f"/cart/items/{offer_id}", json={"quantity": 1, "note": "x" * 301})
    assert too_long.status_code == 422
    stocked = buyer.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1, "note": NOTE})
    assert (stocked.status_code, error_code(stocked)) == (422, "buyer_note_not_accepted")
    noted = buyer.put(f"/cart/items/{offer_id}", json={"quantity": 1, "note": f"  {NOTE}  "})
    assert noted.status_code == 200, noted.text
    assert (_line(noted.json(), offer_id)["note"], _line(noted.json(), offer_id)["problem"]) == (
        NOTE, None,
    )  # fmt: skip
    # Changing how many keeps the note.
    two = add_to_cart(buyer, offer_id, 2)
    assert (_line(two, offer_id)["quantity"], _line(two, offer_id)["note"]) == (2, NOTE)

    placed = checkout(buyer, address_id, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    order = placed.json()
    (part,) = order["seller_orders"]
    (item,) = part["items"]
    assert (item["quantity"], item["made_to_order_days"], item["buyer_note"]) == (2, 7, NOTE)
    # Nothing is on a shelf, so nothing is held.
    assert stock(db, offer_id) == (0, 0)
    assert (
        db.scalar(
            select(func.count())
            .select_from(InventoryReservation)
            .where(InventoryReservation.offer_id == offer_id)
        )
        == 0
    )
    assert buyer.get("/cart").json()["line_count"] == 0

    # The shop reads the note, and confirms with the day it will be ready.
    seen = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part['id']}").json()
    assert seen["needs_ready_by"] is True
    assert [i["buyer_note"] for i in seen["items"]] == [NOTE]
    today = _today()
    missing = _confirm(bazaar, part["id"])
    assert (missing.status_code, error_code(missing)) == (422, "ready_by_required")
    for wrong in (today - timedelta(days=1), today + timedelta(days=91)):
        refused = _confirm(bazaar, part["id"], ready_by=wrong)
        assert (refused.status_code, error_code(refused)) == (422, "ready_by_invalid")
        assert refused.json()["error"]["details"] == {
            "earliest": today.isoformat(), "latest": (today + timedelta(days=90)).isoformat(),
            "fields": [{"field": "ready_by", "kind": "said"}],
        }  # fmt: skip
    ready_by = today + timedelta(days=7)
    confirmed = _confirm(bazaar, part["id"], ready_by=ready_by)
    assert confirmed.status_code == 200, confirmed.text
    assert (confirmed.json()["status"], confirmed.json()["ready_by"]) == (
        "confirmed", ready_by.isoformat(),
    )  # fmt: skip
    # The buyer sees the day and their own words.
    theirs = buyer.get(f"/me/orders/{order['id']}").json()
    (their_part,) = theirs["seller_orders"]
    assert their_part["ready_by"] == ready_by.isoformat()
    assert their_part["items"][0]["buyer_note"] == NOTE


def test_a_ready_day_is_given_only_for_an_item_made_to_order(bazaar: Bazaar) -> None:
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"], 1)
    placed = checkout(buyer, address_id, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    (part,) = placed.json()["seller_orders"]
    seen = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part['id']}").json()
    assert seen["needs_ready_by"] is False
    refused = _confirm(bazaar, part["id"], ready_by=_today() + timedelta(days=2))
    assert (refused.status_code, error_code(refused)) == (422, "ready_by_not_accepted")
    confirmed = _confirm(bazaar, part["id"])
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["ready_by"] is None


def test_a_part_made_to_order_is_overdue_after_its_ready_day_and_the_fulfilment_days(
    bazaar: Bazaar, db: DbSession
) -> None:
    wallet = _wallet(bazaar)
    buyer, address_id = bazaar.buyer()
    # One part with both: an item from stock and one made to order.
    add_to_cart(buyer, bazaar.a128["id"], 1)
    assert (
        buyer.put(
            f"/cart/items/{wallet['offer_id']}", json={"quantity": 1, "note": NOTE}
        ).status_code
        == 200
    )
    placed = checkout(buyer, address_id, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    (part,) = placed.json()["seller_orders"]
    assert stock(db, bazaar.a128["id"]) == (5, 1)
    ready_by = _today() + timedelta(days=3)
    assert _confirm(bazaar, part["id"], ready_by=ready_by).status_code == 200

    # The stock from the shelf stays held as long as the made item may take.
    due = service.made_to_order_hold_until(ready_by, HOLD_DAYS)
    assert due == datetime.combine(
        ready_by + timedelta(days=1 + HOLD_DAYS), datetime.min.time(), ADDIS_ABABA
    )
    db.rollback()
    (expires,) = db.scalars(
        select(InventoryReservation.expires_at)
        .join(OrderItem, OrderItem.id == InventoryReservation.order_item_id)
        .where(OrderItem.seller_order_id == part["id"])
    ).all()
    assert expires == due

    with session_scope() as session:
        assert service.cancel_overdue_fulfilment(session, now=due - timedelta(seconds=1)) == 0
    with session_scope() as session:
        assert service.cancel_overdue_fulfilment(session, now=due) == 1
    mine = buyer.get(f"/me/orders/{placed.json()['id']}").json()
    (cancelled,) = mine["seller_orders"]
    assert (cancelled["status"], cancelled["closed_reason"]) == (
        "cancelled", "fulfilment_hold_expired",
    )  # fmt: skip
    assert stock(db, bazaar.a128["id"]) == (5, 0)
    assert_stock_is_consistent(db)


def test_a_part_made_to_order_alone_is_overdue_too(bazaar: Bazaar) -> None:
    """With nothing from the shelf, no stock hold expires: the ready day alone decides."""
    wallet = _wallet(bazaar, days=2)
    buyer, address_id = bazaar.buyer()
    buyer.put(f"/cart/items/{wallet['offer_id']}", json={"quantity": 1, "note": NOTE})
    placed = checkout(buyer, address_id, {"alpha": "shop_collection"})
    assert placed.status_code == 201, placed.text
    (part,) = placed.json()["seller_orders"]
    ready_by = _today()
    assert _confirm(bazaar, part["id"], ready_by=ready_by).status_code == 200
    due = service.made_to_order_hold_until(ready_by, HOLD_DAYS)
    with session_scope() as session:
        assert service.cancel_overdue_fulfilment(session, now=due - timedelta(minutes=1)) == 0
    with session_scope() as session:
        assert service.cancel_overdue_fulfilment(session, now=due + timedelta(minutes=1)) == 1
    mine = buyer.get(f"/me/orders/{placed.json()['id']}").json()
    assert mine["seller_orders"][0]["status"] == "cancelled"


def test_ordering_again_brings_the_note_back(bazaar: Bazaar) -> None:
    wallet = _wallet(bazaar)
    buyer, address_id = bazaar.buyer()
    buyer.put(f"/cart/items/{wallet['offer_id']}", json={"quantity": 1, "note": NOTE})
    placed = checkout(buyer, address_id, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text

    again = buyer.post(f"/me/orders/{placed.json()['id']}/reorder")
    assert again.status_code == 200, again.text
    assert [line["offer_id"] for line in again.json()["added"]] == [wallet["offer_id"]]
    line = _line(buyer.get("/cart").json(), wallet["offer_id"])
    assert (line["note"], line["problem"]) == (NOTE, None)


def test_a_guest_orders_it_with_a_note_and_the_shop_sees_it(bazaar: Bazaar) -> None:
    wallet = _wallet(bazaar)
    guest = ApiClient(ip="203.0.113.77")
    details = {
        "recipient_name": "Guest Buyer", "phone": "0911777002", "delivery_area_id": bazaar.area_id,
        "landmark": "Next to the Bole post office, green door",
    }  # fmt: skip
    deliveries = [{"store_slug": "alpha", "method": "seller_rider"}]
    add_to_cart(guest, wallet["offer_id"], 1)
    quote = guest.post("/checkout/guest/quote", json={"guest": details, "deliveries": deliveries})
    assert (quote.status_code, error_code(quote)) == (422, "buyer_note_required")

    guest.put(f"/cart/items/{wallet['offer_id']}", json={"quantity": 1, "note": NOTE})
    quote = guest.post("/checkout/guest/quote", json={"guest": details, "deliveries": deliveries})
    assert quote.status_code == 200, quote.text
    placed = guest.post(
        "/checkout/guest",
        json={
            "guest": details, "deliveries": deliveries, "payment_method": "cash",
            "expected_total_santim": quote.json()["grand_total_santim"],
            "idempotency_key": new_idempotency_key(), "bot_token": "solved",
        },
    )  # fmt: skip
    assert placed.status_code == 201, placed.text
    (row,) = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
    seen = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{row['id']}").json()
    assert [i["buyer_note"] for i in seen["items"]] == [NOTE]
    assert seen["needs_ready_by"] is True
