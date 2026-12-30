"""D-182: goods really reach the buyer.

A shop of Addis Ababa says where it sends, like every shop in Ethiopia. MarkX's own prices hold only
in the areas for which staff have set one, and nothing promises one elsewhere; a product goes where
its shop sends from the moment it is put up; and somebody without an account can pick up goods.
Every test here fails on the code before D-182.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from markx.core import settings_store
from markx.delivery import ways
from markx.offers.models import Offer
from markx.search import service as search
from tests.api.test_d108_guest_checkout import _place, _quote, _track, _visitor
from tests.api.test_d180_all_of_ethiopia import place_it, quote
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    create_listing,
    listing_body,
    make_offer,
    make_zone,
    render_product_pictures,
    say_deliveries,
)

SHOP_PRICE = ("seller_rider", 120, 1)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def without_prices(bazaar: Bazaar) -> None:
    """As on the live site: staff have set no price for any area."""
    for zone in bazaar.staff.get("/admin/delivery/zones").json():
        for rate in zone["rates"]:
            gone = bazaar.staff.put(
                f"/admin/delivery/zones/{zone['id']}/rates",
                json={
                    "method": rate["method"], "fee_santim": rate["fee_santim"],
                    "promised_hours": rate["promised_hours"], "is_active": False,
                },
            )  # fmt: skip
            assert gone.status_code == 200, gone.text


def said_by(bazaar: Bazaar) -> dict[str, Any]:
    return dict(bazaar.a.get(f"/seller/{bazaar.a_id}/delivery").json())


def alpha_in(bazaar: Bazaar, zone: str | None) -> dict[str, Any]:
    params = {"zone": zone} if zone else {}
    rows = ApiClient().get(f"/catalog/products/{bazaar.product['slug']}/offers", params=params)
    assert rows.status_code == 200, rows.text
    return next(one for one in rows.json()["offers"] if one["id"] == bazaar.a128["id"])


# -- MarkX's own prices ------------------------------------------------------------------------------


def test_without_a_price_of_markx_nothing_promises_one_and_the_goods_are_picked_up(
    bazaar: Bazaar, db: DbSession
) -> None:
    # Put up for delivery only: without a price nobody could have it at all.
    bazaar.a.patch(
        f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}", json={"offers_shop_collection": False}
    )
    assert alpha_in(bazaar, "bole")["offers_shop_collection"] is False
    without_prices(bazaar)
    said = said_by(bazaar)
    assert (said["said"], said["own_town"], said["markx_prices"]) == (False, "none", False)
    assert said["buyers"]["own_town"] == "none"
    store = ApiClient().get("/catalog/stores/alpha").json()
    assert (store["delivery"]["own_town"], store["delivery"]["other_towns"]) == ("none", "none")
    for zone in (None, "bole"):
        row = alpha_in(bazaar, zone)
        assert (row["brought_in_own_town"], row["offers_shop_collection"]) == (False, True)
        assert row["delivery_fee_santim"] is None
    search.rebuild_all(db)
    db.commit()
    cards = ApiClient().get("/search", params={"zone": "bole", "lang": "en"}).json()["on_cards"]
    card = next(one for one in cards if one["product_id"] == bazaar.product["id"])
    assert (card["door_fee_santim"], card["fetch_there"]) == (None, True)
    assert ApiClient().get("/help").json()["markx_delivery_prices"] == "none"
    # Nor can the shop choose what is not there.
    refused = bazaar.a.put(
        f"/seller/{bazaar.a_id}/delivery", json={"own_town": "markx", "other_towns": "none"}
    )
    assert (refused.status_code, error_code(refused)) == (422, "no_markx_prices")
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    assert error_code(quote(buyer, address_id, {"alpha": "seller_rider"})) == (
        "delivery_method_unavailable"
    )
    assert place_it(buyer, address_id, {"alpha": "shop_collection"}).status_code == 201


def test_a_price_for_one_area_holds_there_and_nowhere_else(bazaar: Bazaar, db: DbSession) -> None:
    quiet = make_zone(
        bazaar.staff, "kality", areas=("Kality",), rider_fee=None, courier_fee=None
    )  # fmt: skip
    said = said_by(bazaar)
    assert (said["own_town"], said["whole_town"], said["markx_prices"]) == ("markx", False, True)
    assert ApiClient().get("/catalog/stores/alpha").json()["delivery"]["whole_town"] is False
    assert ApiClient().get("/help").json()["markx_delivery_prices"] == "some"
    near, far = alpha_in(bazaar, "bole"), alpha_in(bazaar, "kality")
    assert (near["delivery_fee_santim"], near["brought_in_own_town"]) == (15_000, True)
    assert (far["delivery_fee_santim"], far["offers_shop_collection"]) == (None, True)
    # A guest there picks it up.
    visitor = _visitor()
    add_to_cart(visitor, bazaar.a128["id"], 1)
    area = quiet["areas"][0]["id"]
    refused = _quote(visitor, bazaar, {"alpha": "seller_rider"}, delivery_area_id=area)
    assert error_code(refused) == "delivery_method_unavailable"
    assert refused.json()["error"]["details"]["methods"] == ["shop_collection"]
    # Once staff set a price for it too, it holds as everywhere before.
    bazaar.staff.put(
        f"/admin/delivery/zones/{quiet['id']}/rates",
        json={"method": "seller_rider", "fee_santim": 33_300, "promised_hours": 24},
    )
    assert alpha_in(bazaar, "kality")["delivery_fee_santim"] == 33_300
    assert said_by(bazaar)["whole_town"] is True
    assert ApiClient().get("/help").json()["markx_delivery_prices"] == "everywhere"


@pytest.mark.parametrize("rates", [(None, None), (15_000, None), (None, 20_000), (15_000, 20_000)])
def test_the_lists_and_the_product_agree_on_what_can_be_fetched(
    bazaar: Bazaar, db: DbSession, rates: tuple[int | None, int | None]
) -> None:
    """`Sends.collected` for one product and `collected` for a whole query are one rule."""
    make_zone(bazaar.staff, "kality", areas=("Kality",), rider_fee=rates[0], courier_fee=rates[1])
    for rider in (True, False):
        for courier in (True, False):
            for counter in (True, False):
                if not (rider or courier or counter):
                    continue
                changed = bazaar.a.patch(
                    f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}",
                    json={
                        "delivers_by_seller_rider": rider, "delivers_by_partner_courier": courier,
                        "offers_shop_collection": counter,
                    },
                )  # fmt: skip
                assert changed.status_code == 200, changed.text
                db.expire_all()
                offer = db.get_one(Offer, bazaar.a128["id"])
                one = ways.sends(db, [offer.seller_id])[offer.seller_id].collected(offer)
                many = db.scalar(select(ways.collected(db)).where(Offer.id == offer.id))
                left_out = (rates[0] is None or not rider) and (rates[1] is None or not courier)
                assert one is many is (counter or left_out), (rider, courier, counter)


# -- the shop says where it sends ----------------------------------------------------------------------


def test_where_it_sends_is_a_first_step_also_in_addis_ababa(bazaar: Bazaar) -> None:
    def steps() -> dict[str, bool]:
        rows = bazaar.a.get(f"/seller/{bazaar.a_id}/first-steps").json()
        return {one["key"]: one["done"] for one in rows}

    assert steps()["delivery"] is False
    say_deliveries(bazaar.a, bazaar.a_id, own=SHOP_PRICE)
    assert steps()["delivery"] is True


def test_a_shop_that_chose_markxs_price_is_asked_again_when_there_is_none(bazaar: Bazaar) -> None:
    say_deliveries(bazaar.a, bazaar.a_id, own_town="markx")
    path = f"/seller/{bazaar.a_id}/first-steps"

    def step() -> bool:
        return {one["key"]: one["done"] for one in bazaar.a.get(path).json()}["delivery"]

    assert (said_by(bazaar)["markx_gone"], step()) == (False, True)
    without_prices(bazaar)
    said = said_by(bazaar)
    assert (said["said"], said["own_town"], said["markx_gone"]) == (True, "none", True)
    assert step() is False
    # "We do not deliver" is an answer of its own.
    assert say_deliveries(bazaar.a, bazaar.a_id)["markx_gone"] is False
    assert step() is True


def test_a_product_goes_where_its_shop_sends_from_the_moment_it_is_put_up(
    bazaar: Bazaar, db: DbSession
) -> None:
    without_prices(bazaar)
    # Before the shop has said where it sends; and nothing is said of the product's own way.
    body = {"variant_id": bazaar.v256, "condition": "new", "price_santim": 990_000, "quantity": 4}
    made = bazaar.b.post(f"/seller/{bazaar.b_id}/offers", json=body)
    assert made.status_code == 201, made.text
    assert made.json()["delivers_by_seller_rider"] is True
    listing = create_listing(
        bazaar.b, bazaar.b_id,
        {
            key: value
            for key, value in listing_body(bazaar.catalog["phones"]).items()
            if not key.startswith(("delivers_", "offers_shop"))
        },
    )  # fmt: skip
    assert listing.status_code == 201, listing.text
    said = say_deliveries(bazaar.b, bazaar.b_id, own=SHOP_PRICE)
    # What was put up for pick-up only is asked about; these two go at once.
    render_product_pictures(listing.json()["product_id"])
    rows = ApiClient().get("/catalog/stores/beta/offers", params={"zone": "bole"}).json()
    fees = {one["id"]: one["delivery_fee_santim"] for one in rows}
    assert fees[made.json()["id"]] == fees[listing.json()["offer_id"]] == 12_000
    # Unless the shop says otherwise for this product.
    stays = bazaar.b.patch(
        f"/seller/{bazaar.b_id}/offers/{made.json()['id']}",
        json={"delivers_by_seller_rider": False, "offers_shop_collection": True},
    )
    assert stays.status_code == 200, stays.text
    assert said["pick_up_only"] == 1  # beta's 128 GB phone, for pick-up only from the start


def pick_up_only(bazaar: Bazaar) -> list[str]:
    rows = bazaar.b.get(f"/seller/{bazaar.b_id}/delivery/pick-up-only", params={"lang": "en"})
    assert rows.status_code == 200, rows.text
    return [one["offer_id"] for one in rows.json()]


def answers(bazaar: Bazaar, which: str, ids: list[str] | None = None) -> Any:
    return bazaar.b.post(
        f"/seller/{bazaar.b_id}/delivery/pick-up-only",
        json={"which": which, "offer_ids": ids or []},
    )


@pytest.mark.parametrize("which", ["all", "chosen", "none"])
def test_a_shop_is_asked_once_whether_what_is_for_pick_up_only_goes_too(
    bazaar: Bazaar, which: str
) -> None:
    only_there = {"delivers_by_seller_rider": False, "offers_shop_collection": True}
    second = make_offer(bazaar.b, bazaar.b_id, bazaar.v256, **only_there)
    both = {bazaar.b128["id"], second["id"]}
    # Nothing to ask while the shop sends nowhere.
    early = answers(bazaar, "all")
    assert (early.status_code, error_code(early)) == (409, "nothing_to_send")
    assert say_deliveries(bazaar.b, bazaar.b_id)["pick_up_only"] == 0
    said = say_deliveries(bazaar.b, bazaar.b_id, own=SHOP_PRICE)
    assert said["pick_up_only"] == 2
    assert set(pick_up_only(bazaar)) == both

    def goes(offer_id: str) -> bool:
        row = bazaar.b.get(f"/seller/{bazaar.b_id}/offers/{offer_id}").json()
        return bool(row["delivers_by_seller_rider"])

    # Without the answer nothing changes, also when the shop saves its page once more.
    say_deliveries(bazaar.b, bazaar.b_id, own=("seller_rider", 90, 2))
    assert not any(goes(one) for one in both)
    # Another shop's product cannot be named.
    done = answers(bazaar, which, [second["id"], bazaar.a128["id"]])
    assert done.status_code == 200, done.text
    sent = {"all": both, "chosen": {second["id"]}, "none": set()}[which]
    assert done.json()["sent"] == len(sent)
    assert {one for one in both if goes(one)} == sent
    # The first answer stands, also when another tab or another member gives another one later.
    late = answers(bazaar, "all")
    assert (late.status_code, error_code(late)) == (409, "send_too_answered")
    assert {one for one in both if goes(one)} == sent
    # It is asked once.
    again = say_deliveries(bazaar.b, bazaar.b_id, own=SHOP_PRICE, others=("transport", 300, 4))
    assert again["pick_up_only"] == 0


def test_a_shop_whose_products_all_go_is_never_asked(bazaar: Bazaar) -> None:
    assert say_deliveries(bazaar.a, bazaar.a_id, own=SHOP_PRICE)["pick_up_only"] == 0
    # What it keeps at the shop from then on is its own wish.
    bazaar.a.patch(
        f"/seller/{bazaar.a_id}/offers/{bazaar.a128['id']}",
        json={"delivers_by_seller_rider": False, "delivers_by_partner_courier": False},
    )
    assert say_deliveries(bazaar.a, bazaar.a_id, own=SHOP_PRICE)["pick_up_only"] == 0


# -- somebody without an account picks it up -------------------------------------------------------------


@pytest.mark.new_shops_have_hours
def test_a_guest_picks_up_and_reads_where_when_and_the_code(bazaar: Bazaar, db: DbSession) -> None:
    assert ApiClient().get("/checkout/guest/terms").json()["shop_collection"] is True
    assert ApiClient().get("/help").json()["guests_may_collect"] is True
    visitor = _visitor()
    add_to_cart(visitor, bazaar.a128["id"], 1)
    placed = _place(visitor, bazaar, {"alpha": "shop_collection"})
    assert placed.status_code == 201, placed.text
    link = placed.json()["tracking_path"]
    (part,) = _track(link)["seller_orders"]
    # Not before the shop has accepted.
    assert (part["pick_up"], part["handover_code"]) == (None, None)
    path = f"/seller/{bazaar.a_id}/orders/{part['id']}"
    assert bazaar.a.post(f"{path}/confirm").status_code == 200
    (part,) = _track(link)["seller_orders"]
    here = part["pick_up"]
    legal = bazaar.a.get(f"/seller/{bazaar.a_id}/legal").json()
    assert here["address"] == legal["shop_address"]
    assert here["town_name_en"] == "Addis Ababa"
    assert here["week"][0] == {"open": "08:00", "close": "20:00"} | dict.fromkeys(
        ("break_from", "break_to")
    )
    assert here["week"][6] is None
    assert here["opening"]["state"] in ("open", "closed")
    assert part["handover_code"] is None
    assert bazaar.a.post(f"{path}/ready").status_code == 200
    (part,) = _track(link)["seller_orders"]
    assert part["pick_up"]["address"] == legal["shop_address"]
    handed = bazaar.a.post(f"{path}/handover", json={"code": part["handover_code"]})
    assert handed.status_code == 200, handed.text
    (part,) = _track(link)["seller_orders"]
    assert (part["status"], part["pick_up"]) == ("delivered", None)


def test_a_buyer_with_an_account_reads_the_same_and_a_delivery_has_none_of_it(
    bazaar: Bazaar,
) -> None:
    for method, there in (("shop_collection", True), ("seller_rider", False)):
        buyer, address_id = bazaar.buyer()
        add_to_cart(buyer, bazaar.a128["id"])
        order = place_it(buyer, address_id, {"alpha": method}).json()
        part = order["seller_orders"][0]
        bazaar.a.post(f"/seller/{bazaar.a_id}/orders/{part['id']}/confirm")
        (part,) = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"]
        assert (part["pick_up"] is not None) is there


def test_the_switch_in_settings_still_turns_it_off(bazaar: Bazaar, db: DbSession) -> None:
    settings_store.set_setting(db, "guest_checkout.shop_collection", False)
    db.commit()
    visitor = _visitor()
    add_to_cart(visitor, bazaar.a128["id"], 1)
    refused = _place(visitor, bazaar, {"alpha": "shop_collection"}, expected_total=1_850_000)
    assert (refused.status_code, error_code(refused)) == (409, "guest_collection_unavailable")
    assert ApiClient().get("/checkout/guest/terms").json()["shop_collection"] is False
