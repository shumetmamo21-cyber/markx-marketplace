"""D-215: what a shop sells by the kilo is called kilos from the form to the last file, and how many one order
may take is the shop's to say. Every test here fails on the code before."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.catalog.models import Product
from markx.core import settings_store
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import OrderItem, SellerOrder
from markx.telegram_bot import products
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, make_listing, staff_client


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db, stock=30)


def _coffee(bazaar: Bazaar, **more: Any) -> dict[str, Any]:
    return make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"],
        **{"title_en": "Yirgacheffe coffee", "title_am": "የይርጋጨፌ ቡና", "price_santim": 90_000,
           "quantity": 40, "unit": "kilo", **more},
    )  # fmt: skip


def _ordered(bazaar: Bazaar, offer: str, pieces: int, *more: tuple[str, int]) -> tuple[Any, Any]:
    buyer, address = bazaar.buyer()
    for one, many in ((offer, pieces), *more):
        add_to_cart(buyer, one, many)
    answer = checkout(buyer, address, {"alpha": "seller_rider"})
    assert answer.status_code == 201, answer.text
    return buyer, answer.json()


def test_every_page_says_kilos_and_the_sum_is_right(bazaar: Bazaar, db: DbSession) -> None:
    made = _coffee(bazaar)
    assert made["unit"] == "kilo"
    page = ApiClient().get(f"/catalog/products/{made['slug']}?lang=en").json()
    assert page["unit"] == "kilo"
    (offer,) = ApiClient().get(f"/catalog/products/{made['slug']}/offers").json()["offers"]
    assert (offer["unit"], offer["most_per_order"]) == ("kilo", None)
    buyer, order = _ordered(bazaar, made["offer_id"], 12, (bazaar.a128["id"], 2))
    cart = buyer.get("/cart").json()
    assert cart["line_count"] == 0
    (part,) = order["seller_orders"]
    (kilos,) = [one for one in part["items"] if one["unit"] == "kilo"]
    assert (kilos["quantity"], kilos["line_total_santim"]) == (12, 12 * 90_000)
    assert part["items_total_santim"] == 12 * 90_000 + 2 * 1_850_000
    shop = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part['id']}?lang=en").json()
    assert {(one["quantity"], one["unit"]) for one in shop["items"]} == {(12, "kilo"), (2, "piece")}
    assert stock(db, made["offer_id"]) == (40, 12)
    assert_stock_is_consistent(db)
    # What was ordered stays kilos, whatever the shop sells it by later.
    changed = bazaar.a.patch(
        f"/seller/{bazaar.a_id}/listings/{made['product_id']}", json={"unit": "pack"}
    )
    assert changed.status_code == 200, changed.text
    again = buyer.get(f"/me/orders/{order['id']}?lang=en").json()["seller_orders"][0]["items"]
    assert sorted(one["unit"] for one in again) == ["kilo", "piece"]


def test_every_message_says_kilos_and_adds_them_to_nothing(bazaar: Bazaar, db: DbSession) -> None:
    made = _coffee(bazaar)
    _, order = _ordered(bazaar, made["offer_id"], 12, (bazaar.a128["id"], 2))
    its = uuid.UUID(order["seller_orders"][0]["id"])
    assert products.in_all(db, its, "en") == "2 pieces, 12 kilos"
    assert products.in_all(db, its, "am") == "2 ፍሬ፣ 12 ኪሎ"
    # Of pieces alone the number, as before.
    _, other = _ordered(bazaar, bazaar.a256["id"], 3)
    alone = uuid.UUID(other["seller_orders"][0]["id"])
    assert products.in_all(db, alone, "en") == 3


def test_the_export_the_desk_and_the_price_list(bazaar: Bazaar, db: DbSession) -> None:
    made = _coffee(bazaar)
    _ordered(bazaar, made["offer_id"], 12, (bazaar.a128["id"], 2))
    day = str(datetime.now(ADDIS_ABABA).date())
    finance = staff_client(db, "0911000305", StaffRole.FINANCE)
    answer = finance.get("/admin/exports/seller-orders", params={"first_day": day, "last_day": day})
    assert answer.status_code == 200, answer.text
    (row,) = csv.DictReader(io.StringIO(answer.content.decode("utf-8-sig")))
    assert row["ordered"] == "2 pieces, 12 kilos"
    desk = bazaar.staff.get("/admin/orders", params={"show": "all"}).json()
    (line,) = desk["orders"]
    assert sorted((one["quantity"], one["unit"]) for one in line["amounts"]) == [
        (2, "piece"),
        (12, "kilo"),
    ]
    for language, words in (("en", "ETB 900 a kilo"), ("am", "በኪሎ 900 ብር")):
        shown = bazaar.a.get(f"/seller/{bazaar.a_id}/price-list", params={"list_lang": language})
        assert shown.status_code == 200, shown.text
        assert words in shown.json()["text"].replace("\u00a0", " ")


def test_the_shop_says_how_many_one_order_may_take(bazaar: Bazaar, db: DbSession) -> None:
    made = _coffee(bazaar)
    path = f"/seller/{bazaar.a_id}/offers/{made['offer_id']}"
    for wrong in (0, 1000, 1.5):
        assert bazaar.a.patch(path, json={"most_per_order": wrong}).status_code == 422
    assert bazaar.a.patch(path, json={"most_per_order": 2}).json()["most_per_order"] == 2
    # A new price says nothing of it, and null takes it away.
    assert bazaar.a.patch(path, json={"price_santim": 95_000}).json()["most_per_order"] == 2
    buyer, address = bazaar.buyer()
    cart = add_to_cart(buyer, made["offer_id"], 3)
    (line,) = cart["groups"][0]["items"]
    assert (line["problem"], line["most_per_order"], cart["can_check_out"]) == (
        "most_per_order",
        2,
        False,
    )
    refused = checkout(
        buyer, address, {"alpha": "seller_rider"}, expected_total=3 * 95_000 + 15_000
    )
    assert (refused.status_code, error_code(refused)) == (409, "most_per_order")
    assert refused.json()["error"]["details"]["limit"] == 2
    assert stock(db, made["offer_id"]) == (40, 0)
    add_to_cart(buyer, made["offer_id"], 2)
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201
    assert bazaar.a.patch(path, json={"most_per_order": None}).json()["most_per_order"] is None
    add_to_cart(buyer, made["offer_id"], 20)
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201
    # The goods of the shared catalogue have it too.
    phone = f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}"
    assert bazaar.a.patch(phone, json={"most_per_order": 1}).json()["most_per_order"] == 1
    assert (
        add_to_cart(buyer, bazaar.a128["id"], 2)["groups"][0]["items"][0]["problem"]
        == "most_per_order"
    )


def test_how_many_there_are_is_said_only_to_who_wants_more(bazaar: Bazaar) -> None:
    made = _coffee(bazaar)
    buyer, _ = bazaar.buyer()

    def line(pieces: int) -> tuple[int, str | None]:
        (one,) = add_to_cart(buyer, made["offer_id"], pieces)["groups"][0]["items"]
        return one["available"], one["problem"]

    assert line(40) == (5, None)
    assert line(41) == (40, "not_enough_stock")


def test_a_cart_from_before_is_asked_when_the_price_is_for_something_else(bazaar: Bazaar) -> None:
    """900 birr a piece and 900 birr a kilo are two prices."""
    made = _coffee(bazaar, unit="piece")
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, made["offer_id"], 2)
    bazaar.a.patch(f"/seller/{bazaar.a_id}/listings/{made['product_id']}", json={"unit": "kilo"})
    cart = buyer.get("/cart").json()
    (line,) = cart["groups"][0]["items"]
    assert (line["unit_seen"], line["unit"], line["price_changed"]) == ("piece", "kilo", True)
    refused = checkout(buyer, address, {"alpha": "seller_rider"})
    assert error_code(refused) == "price_changed"
    assert buyer.post("/cart/accept-changes").status_code == 200
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201


def test_a_problem_with_three_of_twelve_kilos(bazaar: Bazaar, db: DbSession) -> None:
    made = _coffee(bazaar)
    buyer, order = _ordered(bazaar, made["offer_id"], 12)
    part = order["seller_orders"][0]
    path = f"/seller/{bazaar.a_id}/orders/{part['id']}"
    for step in ("confirm", "ready", "dispatch"):
        assert bazaar.a.post(f"{path}/{step}", json={}).status_code == 200
    mine = f"/me/orders/{order['id']}"
    code = buyer.get(mine).json()["seller_orders"][0]["handover_code"]
    assert bazaar.a.post(f"{path}/handover", json={"code": code}).status_code == 200
    item = part["items"][0]["id"]
    said = buyer.post(
        f"{mine}/seller-orders/{part['id']}/problem",
        json={"problem_type": "damaged", "description": "Three kilos are damp", "wish": "part_back",
              "goods": {item: 3}},
    )  # fmt: skip
    assert said.status_code == 200, said.text
    seen = bazaar.a.get(path).json()
    assert [(one["order_item_id"], one["quantity"]) for one in seen["problem"]["goods"]] == [
        (item, 3)
    ]
    assert seen["items"][0]["unit"] == "kilo"
    db.rollback()
    row = db.scalar(
        select(OrderItem).join(SellerOrder).where(SellerOrder.id == uuid.UUID(part["id"]))
    )
    assert row is not None
    assert (row.unit, row.quantity) == ("kilo", 12)


def test_something_digital_is_sold_by_the_copy(bazaar: Bazaar) -> None:
    from tests.factories import create_listing, listing_body

    body = listing_body(
        bazaar.catalog["electronics"], unit="kilo", quantity=0, digital_delivery="key",
        delivers_by_seller_rider=False, offers_shop_collection=False,
    )  # fmt: skip
    refused = create_listing(bazaar.a, bazaar.a_id, body, photos=1)
    assert (refused.status_code, error_code(refused)) == (422, "digital_by_the_piece")


def test_the_limits_of_a_line_are_the_same_everywhere(bazaar: Bazaar, db: DbSession) -> None:
    """A bill is worked out from the line, however many there are in it."""
    settings_store.set_setting(db, "orders.max_order_value_santim", 10_000_000_000)
    settings_store.set_setting(db, "risk.confirmed_max_order_value_santim", 10_000_000_000)
    db.commit()
    made = _coffee(bazaar, quantity=999, price_santim=1_333)
    _, order = _ordered(bazaar, made["offer_id"], 999)
    (part,) = order["seller_orders"]
    assert part["items"][0]["line_total_santim"] == 999 * 1_333
    assert stock(db, made["offer_id"]) == (999, 999)


def test_order_again_and_the_line_of_prices_know_that_it_is_another_unit_now(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Three pieces of then are no three kilos, and a price for a piece is no point on the line of a kilo."""
    sold = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="Honey", quantity=20,
        price_santim=90_000,
    )  # fmt: skip
    buyer = bazaar.buyer()
    add_to_cart(buyer[0], sold["offer_id"], 3)
    order = checkout(buyer[0], buyer[1], {"alpha": "seller_rider"}).json()
    product = f"/seller/{bazaar.a_id}/listings/{sold['product_id']}"
    assert bazaar.a.patch(product, json={"unit": "kilo"}).status_code == 200
    again = buyer[0].post(f"/me/orders/{order['id']}/reorder").json()
    (line,) = again["added"]
    assert (line["unit"], line["paid_unit"]) == ("kilo", "piece")
    db.rollback()
    slug = db.scalar(select(Product.slug).where(Product.id == uuid.UUID(sold["product_id"])))
    history = ApiClient().get(f"/catalog/products/{slug}/price-history").json()
    assert (history["unit"], history["from_day"]) == ("kilo", history["to_day"])
