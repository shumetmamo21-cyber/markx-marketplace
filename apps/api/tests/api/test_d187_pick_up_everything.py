"""D-187: whoever picks everything up at the shop is asked for no place.

A cart says which shops' goods can all be picked up. Then a name and a phone number are enough, with
an account and without one; everything that is brought still needs a place. No page and no message of
such an order speaks of a place that nobody gave. And what a bus brought is not paid in cash, also not
in the shop's own words, while MarkX's staff read how those goods went.
Every test here fails on the code before D-187.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.core import settings_store
from markx.delivery.models import DeliveryZone, Town
from markx.notifications.texts import render, render_telegram
from markx.offers import selectors as offer_selectors
from markx.orders.models import Order, SellerOrder
from markx.orders.service import next_best_offers
from markx.sellers.models import Seller
from tests.api.test_d108_guest_checkout import _track, _visitor
from tests.api.test_d180_all_of_ethiopia import BUS, Country, _in_days, _packed
from tests.api.test_d183_nobody_gets_stuck import confirms
from tests.bazaar import Bazaar, assert_stock_is_consistent
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, new_idempotency_key, say_deliveries, say_where_buyers_pay

WHO = {"recipient_name": "Hana  Tesfaye", "phone": "0911445566"}
BOTH = {"alpha": "shop_collection", "beta": "shop_collection"}
# Everything about a place, as the pages read it from an order's own copy.
OF_A_PLACE = (
    "address_id", "phone2", "area_name_am", "area_name_en", "zone_code", "zone_name_am", "zone_name_en",
    "city", "town_name_am", "town_name_en", "region_name_am", "region_name_en", "place_name",
    "town_has_areas", "landmark", "latitude", "longitude", "driver_notes", "gate_photo_id",
)  # fmt: skip


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _ways(ways: dict[str, str]) -> list[dict[str, str]]:
    return [{"store_slug": slug, "method": method} for slug, method in ways.items()]


def _account(phone: str = "0911555900") -> ApiClient:
    """Somebody with an account and no address in it."""
    buyer = ApiClient()
    buyer.sign_in(phone)
    assert buyer.get("/me/addresses").json() == []
    return buyer


class Buys:
    """The checkout with an account or as a guest, without a place."""

    def __init__(self, client: ApiClient, *, guest: bool) -> None:
        self.client, self.guest = client, guest

    def _body(self, ways: dict[str, str], who: dict[str, Any]) -> dict[str, Any]:
        return {"guest" if self.guest else "pick_up": who, "deliveries": _ways(ways)}

    def quote(self, ways: dict[str, str] = BOTH, who: dict[str, Any] = WHO) -> Any:
        path = "/checkout/guest/quote" if self.guest else "/checkout/quote"
        return self.client.post(path, params={"lang": "en"}, json=self._body(ways, who))

    def place(
        self, ways: dict[str, str] = BOTH, *, total: int, key: str | None = None, **more: Any
    ) -> Any:
        body = {
            **self._body(ways, more.pop("who", WHO)), "payment_method": "cash",
            "expected_total_santim": total, "idempotency_key": key or new_idempotency_key(), **more,
        }  # fmt: skip
        if self.guest:
            body["bot_token"] = "solved"
        path = "/checkout/guest" if self.guest else "/checkout"
        return self.client.post(path, params={"lang": "en"}, json=body)


@pytest.fixture(params=["account", "guest"])
def buys(request: pytest.FixtureRequest, bazaar: Bazaar) -> Buys:
    """The cart holds goods of two shops."""
    guest = request.param == "guest"
    client = _visitor() if guest else _account()
    for offer in (bazaar.a128, bazaar.b128):
        add_to_cart(client, offer["id"])
    return Buys(client, guest=guest)


def _order(db: DbSession) -> Order:
    db.expire_all()
    db.rollback()
    return db.scalars(select(Order)).one()


# -- the cart ----------------------------------------------------------------------------------------


def test_the_cart_says_what_can_be_picked_up_also_without_a_place(bazaar: Bazaar) -> None:
    visitor = _visitor()
    for offer in (bazaar.a128, bazaar.b128):
        add_to_cart(visitor, offer["id"])

    def can(**zone: str) -> dict[str, bool]:
        cart = visitor.get("/cart", params={"lang": "en", **zone})
        assert cart.status_code == 200, cart.text
        return {one["store_slug"]: one["can_collect"] for one in cart.json()["groups"]}

    assert can() == can(zone="bole") == {"alpha": True, "beta": True}
    # One product that a shop only brings keeps the whole of that shop's part from being picked up.
    add_to_cart(visitor, bazaar.a256["id"])
    changed = bazaar.a.patch(
        f"/seller/{bazaar.a_id}/offers/{bazaar.a256['id']}", json={"offers_shop_collection": False}
    )
    assert changed.status_code == 200, changed.text
    assert can() == can(zone="bole") == {"alpha": False, "beta": True}


# -- the order ---------------------------------------------------------------------------------------


def test_a_name_and_a_number_are_enough(bazaar: Bazaar, db: DbSession, buys: Buys) -> None:
    quote = buys.quote()
    assert quote.status_code == 200, quote.text
    read = quote.json()
    assert (read["delivery_total_santim"], read["zone_code"], read["cash_possible"]) == (0, None, True)  # fmt: skip
    assert [one["delivery_method"] for one in read["groups"]] == ["shop_collection"] * 2
    assert all(one["town_name_en"] == "Addis Ababa" for one in read["groups"])
    key = new_idempotency_key()
    seen = [
        {"store_slug": one["store_slug"], "fee_santim": 0, "promised_hours": None}
        for one in read["groups"]
    ]
    placed = buys.place(total=read["grand_total_santim"], key=key, read=seen)
    assert placed.status_code == 201, placed.text
    order = _order(db)
    copy = order.address_snapshot
    assert (copy["recipient_name"], copy["phone"], copy["collected"]) == (
        "Hana Tesfaye",
        "+251911445566",
        True,
    )
    assert {name: copy[name] for name in OF_A_PLACE} == dict.fromkeys(OF_A_PLACE)
    assert set(copy) == {*OF_A_PLACE, "recipient_name", "phone", "collected"}
    assert (order.delivery_total_santim, order.is_digital) == (0, False)
    # "Collected in a zone": one of the town in which the shop stands.
    zone = db.get_one(DeliveryZone, order.delivery_zone_id)
    first = db.scalars(select(SellerOrder).order_by(SellerOrder.id)).first()
    assert first is not None
    assert zone.town_id == db.get_one(Seller, first.seller_id).town_id
    # Sent again after an answer that was lost, it is the same order.
    again = buys.place(total=read["grand_total_santim"], key=key, read=seen)
    assert again.status_code == 200, again.text
    assert again.json().get("order_code", again.json().get("code")) == order.code
    assert_stock_is_consistent(db)


def test_what_is_brought_needs_a_place(bazaar: Bazaar, db: DbSession, buys: Buys) -> None:
    for ways in (
        {"alpha": "seller_rider", "beta": "shop_collection"},
        {"alpha": "seller_rider", "beta": "seller_rider"},
    ):
        refused = buys.quote(ways)
        assert (refused.status_code, error_code(refused)) == (422, "address_required"), refused.text
        refused = buys.place(ways, total=3_655_000)
        assert (refused.status_code, error_code(refused)) == (422, "address_required"), refused.text
    # A shop that is not answered for, and one whose goods are not there to be picked up.
    assert error_code(buys.quote({"alpha": "shop_collection"})) == "delivery_choice_missing"
    bazaar.a.patch(
        f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}", json={"offers_shop_collection": False}
    )
    refused = buys.quote()
    assert (refused.status_code, error_code(refused)) == (409, "delivery_method_unavailable")
    assert refused.json()["error"]["details"]["store_slug"] == "alpha"
    assert db.scalars(select(Order)).all() == []


def test_the_name_and_the_number_are_checked_as_in_an_address(buys: Buys) -> None:
    for wrong, code in (
        ({**WHO, "phone": "0111223344"}, "phone_invalid"),
        ({**WHO, "recipient_name": "H"}, "validation_failed"),
        ({"phone": WHO["phone"]}, "validation_failed"),
    ):
        refused = buys.quote(who=wrong)
        assert (refused.status_code, error_code(refused)) == (422, code), refused.text


def test_half_a_place_is_refused(bazaar: Bazaar) -> None:
    visitor = _visitor()
    add_to_cart(visitor, bazaar.b128["id"])
    guest = Buys(visitor, guest=True)
    there = {"beta": "shop_collection"}
    for half in (
        {"delivery_area_id": bazaar.area_id}, {"landmark": "The green gate"}, {"phone2": "0922445566"},
        {"driver_notes": "Ring twice"}, {"latitude": 9.0, "longitude": 38.7}, {"place_name": "Shebedino"},
    ):  # fmt: skip
        refused = guest.quote(there, {**WHO, **half})
        assert (refused.status_code, error_code(refused)) == (422, "validation_failed"), half
    assert guest.quote(there).status_code == 200
    # An address, or who picks it up: never both.
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, bazaar.b128["id"])
    both = {"address_id": address_id, "pick_up": WHO, "deliveries": _ways(there)}
    assert error_code(buyer.post("/checkout/quote", json=both)) == "validation_failed"
    neither = {"address_id": None, "deliveries": _ways(there)}
    assert error_code(buyer.post("/checkout/quote", json=neither)) == "address_required"


def test_the_switch_for_guests_still_turns_it_off(bazaar: Bazaar, db: DbSession) -> None:
    settings_store.set_setting(db, "guest_checkout.shop_collection", False)
    db.commit()
    visitor = _visitor()
    add_to_cart(visitor, bazaar.b128["id"])
    guest = Buys(visitor, guest=True)
    there = {"beta": "shop_collection"}
    for refused in (guest.quote(there), guest.place(there, total=1_790_000)):
        assert (refused.status_code, error_code(refused)) == (409, "guest_collection_unavailable")
    # With an account it goes on.
    buyer = _account()
    add_to_cart(buyer, bazaar.b128["id"])
    assert Buys(buyer, guest=False).quote(there).status_code == 200


def test_the_limits_for_a_guest_are_as_they_were(bazaar: Bazaar, db: DbSession) -> None:
    settings_store.set_setting(db, "risk.new_account_max_open_orders", 1)
    db.commit()
    for ip, code in (("203.0.113.10", None), ("203.0.113.11", "new_buyer_too_many_open_orders")):
        visitor = _visitor(ip)
        add_to_cart(visitor, bazaar.b128["id"])
        placed = Buys(visitor, guest=True).place({"beta": "shop_collection"}, total=1_790_000)
        if code is None:
            assert placed.status_code == 201, placed.text
        else:  # the same number from another phone
            assert error_code(placed) == code


# -- who reads it ------------------------------------------------------------------------------------


class Ordered:
    """Placed, with a part of each shop."""

    def __init__(self, bazaar: Bazaar, buys: Buys) -> None:
        placed = buys.place(total=buys.quote().json()["grand_total_santim"])
        assert placed.status_code == 201, placed.text
        self.said, self.buys = placed.json(), buys
        self.code = self.said["order_code" if buys.guest else "code"]
        self.part = self.mine()["id"]
        self.shop = f"/seller/{bazaar.a_id}/orders/{self.part}"

    def mine(self) -> dict[str, Any]:
        """Alpha's part, on the buyer's own page or the guest's."""
        if self.buys.guest:
            order = _track(self.said["tracking_path"])
        else:
            order = self.buys.client.get(f"/me/orders/{self.said['id']}").json()
        return next(one for one in order["seller_orders"] if one["store_slug"] == "alpha")


def test_every_page_of_it_copes_without_a_place(bazaar: Bazaar, buys: Buys) -> None:
    order = Ordered(bazaar, buys)
    # The shop decides without an area, and reads whom to expect once it has accepted.
    before = bazaar.a.get(order.shop).json()
    assert before["delivery_method"] == "shop_collection"
    assert (before["buyer"], before["delivery_area"]["area_name_en"]) == (None, None)
    assert before["delivery_area"]["town_has_areas"] is True
    assert bazaar.a.post(f"{order.shop}/confirm").status_code == 200
    assert bazaar.a.get(order.shop).json()["buyer"] == {
        "recipient_name": "Hana Tesfaye", "phone": "+251911445566",
        **dict.fromkeys(("phone2", "landmark", "latitude", "longitude", "driver_notes")),
    }  # fmt: skip
    listed = bazaar.a.get(f"/seller/{bazaar.a_id}/orders").json()
    assert [one["id"] for one in listed] == [order.part]
    (customer,) = bazaar.a.get(f"/seller/{bazaar.a_id}/customers").json()
    assert (customer["name"], customer["area_name"]) == ("Hana Tesfaye", "")
    # The staff's page, their list of places that somebody typed, and what waits to be sent.
    desk = bazaar.staff.get(f"/admin/orders/{order.code}", params={"lang": "en"}).json()["address"]
    assert (desk["recipient_name"], desk["landmark"]) == ("Hana Tesfaye", None)
    assert bazaar.staff.get("/admin/dispatch-board").json() == []
    places = bazaar.staff.get("/admin/delivery/places")
    assert (places.status_code, places.json()["typed"]) == (200, [])
    # Packed, picked up with the code, and paid at the shop.
    assert bazaar.a.post(f"{order.shop}/ready").status_code == 200
    mine = order.mine()
    assert mine["pick_up"]["town_name_en"] == "Addis Ababa"
    handed = bazaar.a.post(f"{order.shop}/handover", json={"code": mine["handover_code"]})
    assert handed.status_code == 200, handed.text
    paid = bazaar.a.post(f"{order.shop}/payment", json={"method": "cash"})
    assert paid.status_code == 200, paid.text


def test_what_was_picked_up_was_not_delivered(bazaar: Bazaar) -> None:
    params = {"order_code": "MX-7K3F9Q"}
    for lang, words in (("en", "was handed over to you"), ("am", "ተረክበዋል")):
        for text in (render("order.delivered", params, lang), render_telegram("order.delivered", params, lang)):  # fmt: skip
            assert words in text
            assert "was delivered" not in text


def test_staff_confirm_by_phone_what_has_no_place(bazaar: Bazaar, buys: Buys) -> None:
    order = Ordered(bazaar, buys)
    for step in ("confirm", "ready"):
        assert bazaar.a.post(f"{order.shop}/{step}").status_code == 200
    page = bazaar.staff.get(f"/admin/orders/{order.code}").json()
    part = next(one for one in page["seller_orders"] if one["id"] == order.part)
    assert part["by_phone"]["possible"] is True
    done = confirms(bazaar.staff, order.part)
    assert done.status_code == 200, done.text


def test_another_shop_is_suggested_in_the_town_to_which_the_buyer_would_have_come(
    country: Country, db: DbSession
) -> None:
    """Bahir Dar's shop has the same phone for less, and sends it nowhere."""
    country.c.patch(
        f"/seller/{country.c_id}/offers/{country.c128['id']}",
        json={"offers_shop_collection": True, "price_santim": 1_000_000},
    )
    buyer = _account()
    add_to_cart(buyer, country.a128["id"])
    buys = Buys(buyer, guest=False)
    placed = buys.place({"alpha": "shop_collection"}, total=1_850_000)
    assert placed.status_code == 201, placed.text
    order = placed.json()
    part = order["seller_orders"][0]["id"]
    gone = country.a.post(
        f"/seller/{country.a_id}/orders/{part}/decline", json={"reason": "Sold out"}
    )
    assert gone.status_code == 200, gone.text
    others = buyer.get(f"/me/orders/{order['id']}/seller-orders/{part}/alternatives").json()
    assert [one["offer"]["store_slug"] for one in others] == ["beta"]
    # Without a town the cheapest of all would come first, wherever it is.
    db.rollback()
    row = db.get_one(SellerOrder, part)
    anywhere = offer_selectors.next_best_offer(
        db, country.v128, zone_code=None, exclude_seller_id=row.seller_id
    )
    assert anywhere is not None
    assert anywhere["store_slug"] == "tana"
    assert next_best_offers(db, row, db.get_one(Order, row.order_id))


@pytest.fixture
def country(db: DbSession) -> Country:
    return Country(db)


def test_a_shop_in_another_town_gives_the_order_its_own_zone(
    country: Country, db: DbSession
) -> None:
    country.c.patch(
        f"/seller/{country.c_id}/offers/{country.c128['id']}", json={"offers_shop_collection": True}
    )
    visitor = _visitor()
    add_to_cart(visitor, country.c128["id"])
    placed = Buys(visitor, guest=True).place({"tana": "shop_collection"}, total=1_800_000)
    assert placed.status_code == 201, placed.text
    zone = db.get_one(DeliveryZone, _order(db).delivery_zone_id)
    assert db.get_one(Town, zone.town_id).code == "bahir_dar"


# -- goods that a bus brought --------------------------------------------------------------------------


def test_what_a_bus_brought_is_not_paid_in_cash_and_staff_read_how_it_went(
    country: Country,
) -> None:
    say_deliveries(country.c, country.c_id, others=("transport", 250, 3))
    say_where_buyers_pay(country.c, country.c_id)
    buyer, order = country.order("hawassa", country.c128, "tana", "transport")
    part, base = _packed(country.c, country.c_id, order)
    code = order["code"]

    def on_the_desk() -> tuple[dict[str, Any], dict[str, Any]]:
        page = country.staff.get(f"/admin/orders/{code}", params={"lang": "en"})
        assert page.status_code == 200, page.text
        return page.json()["address"], page.json()["seller_orders"][0]

    to, one = on_the_desk()
    assert (one["town_name_en"], to["town_name_en"]) == ("Bahir Dar", "Hawassa")
    assert (one["delivery_method"], one["shipment"]["to_other_town"]) == ("transport", True)
    assert one["shipment"]["courier_name"] is None  # not sent yet
    sent = country.c.post(f"{base}/dispatch", json={**BUS, "arrives_on": _in_days(2)})
    assert sent.status_code == 200, sent.text
    mine = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    handed = country.c.post(f"{base}/handover", json={"code": mine["handover_code"]})
    assert handed.status_code == 200, handed.text
    cash = country.c.post(f"{base}/payment", json={"method": "cash"})
    assert (cash.status_code, error_code(cash)) == (422, "cash_not_by_transport")
    assert country.c.get(base).json()["paid_at"] is None
    paid = country.c.post(f"{base}/payment", json={"method": "telebirr"})
    assert paid.status_code == 200, paid.text
    # A problem comes to staff: they read with whom the goods went, and for which day.
    told = buyer.post(
        f"/me/orders/{order['id']}/seller-orders/{part}/problem",
        json={"problem_type": "suspected_fake", "description": "It is not the real one."},
    )
    assert told.status_code == 200, told.text
    _, one = on_the_desk()
    way = one["shipment"]
    assert (way["courier_name"], way["courier_phone"], way["arrives_on"]) == (
        "Selam Bus",
        "0911 22 33 44",
        _in_days(2),
    )
    decided = country.staff.post(
        f"/admin/orders/seller-orders/{part}/resolve-problem",
        json={"decision": "seller_refunded", "reason": "The shop gives it back."},
    )
    assert decided.status_code == 200, decided.text
    # Also once it has ended: the buyer's own page says nothing of it any more.
    _, one = on_the_desk()
    assert (one["status"], one["shipment"]["courier_name"]) == ("refunded", "Selam Bus")
