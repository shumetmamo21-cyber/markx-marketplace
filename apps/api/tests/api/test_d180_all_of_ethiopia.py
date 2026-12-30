"""D-180: everybody in Ethiopia can open a shop on MarkX, and everybody can buy.

A shop says where it stands and where it sends, for how much and in how many days; every page says
what holds for the buyer's own place, and an order costs exactly that. What nobody sends there is
found, and says so. Every test here fails on the code before D-180.
"""

from __future__ import annotations

import itertools
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.amharic import texts as amharic_texts
from markx.audit.models import AuditLog
from markx.core import settings_store
from markx.delivery.models import RiderLink, Shipment
from markx.kept.texts import TEMPLATES as KEPT
from markx.notifications.models import Notification
from markx.notifications.texts import render, render_telegram
from markx.orders import desk, service, stalled
from markx.orders.deadlines import ADDIS_ABABA
from markx.orders.models import SellerOrder
from markx.search import service as search
from tests.api.test_d108_guest_checkout import _track
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    address_body,
    make_offer,
    make_seller,
    make_zone,
    new_idempotency_key,
    say_deliveries,
    say_where_buyers_pay,
    staff_client,
    start_application,
    submit_application,
    town_zones,
)

TOWNS = ("hawassa", "bahir_dar", "gondar", "mekelle", "other_oromia", "other_sidama")


class Country(Bazaar):
    """The bazaar of Addis Ababa, and a shop in Bahir Dar that sells the same phone."""

    def __init__(self, db: DbSession) -> None:
        super().__init__(db)
        self.areas = {"bole": self.area_id, **town_zones(db, *TOWNS)}
        self.c, self.c_id = make_seller(
            self.staff, "0911000003", tin="0000000003", trade_name="Tana", town="bahir_dar",
            contact_phone="0911000003",
        )  # fmt: skip
        self.c128 = make_offer(
            self.c, self.c_id, self.v128, price_santim=1_800_000, quantity=9,
            offers_shop_collection=False,
        )  # fmt: skip
        self.slug = self.product["slug"]
        self.again(db)

    def again(self, db: DbSession) -> None:
        """The search knows the goods as they are now."""
        db.commit()
        search.rebuild_all(db)
        db.commit()

    def buys_in(self, place: str, **address: Any) -> tuple[ApiClient, str]:
        phone = f"09116660{self._buyers:02d}"
        self._buyers += 1
        buyer = ApiClient()
        buyer.sign_in(phone)
        made = buyer.post("/me/addresses", json=address_body(self.areas[place], **address))
        assert made.status_code == 201, made.text
        return buyer, str(made.json()["id"])

    def order(
        self, place: str, offer: dict[str, Any], slug: str, method: str, *, pay: str = "telebirr"
    ) -> tuple[ApiClient, dict[str, Any]]:
        buyer, address_id = self.buys_in(place)
        add_to_cart(buyer, offer["id"])
        placed = place_it(buyer, address_id, {slug: method}, pay=pay)
        assert placed.status_code == 201, placed.text
        return buyer, dict(placed.json())


def quote(buyer: ApiClient, address_id: str, ways: dict[str, str]) -> Any:
    choices = [{"store_slug": slug, "method": method} for slug, method in ways.items()]
    return buyer.post("/checkout/quote", json={"address_id": address_id, "deliveries": choices})


def place_it(
    buyer: ApiClient, address_id: str, ways: dict[str, str], *, pay: str = "telebirr",
    read: dict[str, Any] | None = None,
) -> Any:  # fmt: skip
    """Orders at what was read on the review step (`read`; else what stands there now)."""
    read = read or quote(buyer, address_id, ways).json()
    return buyer.post(
        "/checkout",
        json={
            "address_id": address_id,
            "deliveries": [{"store_slug": slug, "method": method} for slug, method in ways.items()],
            "payment_method": pay,
            "expected_total_santim": read["grand_total_santim"],
            "idempotency_key": new_idempotency_key(),
            "read": [
                {
                    "store_slug": group["store_slug"],
                    "fee_santim": group["delivery_fee_santim"],
                    "promised_hours": group["promised_hours"],
                }
                for group in read["groups"]
            ],
        },
    )


@pytest.fixture
def country(db: DbSession) -> Country:
    return Country(db)


# -- the places ------------------------------------------------------------------------------------


def test_the_list_has_all_regions_and_hundreds_of_towns_in_both_languages(db: DbSession) -> None:
    said = ApiClient().get("/delivery/towns").json()
    assert len(said["regions"]) == 14
    listed = [town for town in said["towns"] if not town["is_other"]]
    assert len(listed) == 349
    # "Another place" of each region, for whoever does not find the town.
    assert sorted(t["region"] for t in said["towns"] if t["is_other"]) == sorted(
        region["code"] for region in said["regions"]
    )
    for town in said["towns"]:
        assert town["name_en"].isascii() or "'" in town["name_en"], town
        assert any("\u1200" <= sign <= "\u135a" for sign in town["name_am"]), town
    by_code = {town["code"]: town for town in listed}
    for code, name in (("hawassa", "Hawassa"), ("mekelle", "Mekelle"), ("jijiga", "Jijiga")):
        assert by_code[code]["name_en"] == name
    # MarkX has prices for its areas in Addis Ababa, and nowhere else.
    assert [t["code"] for t in said["towns"] if t["markx_prices"]] == ["addis_ababa"]


def test_a_buyer_finds_neighbourhoods_in_addis_ababa_and_towns_elsewhere(country: Country) -> None:
    said = ApiClient().get("/delivery/places").json()
    places = {place["zone"]: place for place in said["places"]}
    assert places["bole"]["in_en"] == "Addis Ababa"
    assert places["bole"]["area_id"] == country.area_id
    assert (places["hawassa"]["name_en"], places["hawassa"]["in_en"]) == ("Hawassa", None)
    assert places["hawassa"]["area_id"] == country.areas["hawassa"]
    assert places["other_oromia"]["is_other"]
    # No more of a place than what its list shows and a form sends.
    assert set(places["bole"]) == {
        "zone", "area_id", "region", "name_am", "name_en", "others", "in_am", "in_en", "is_other",
    }  # fmt: skip
    # The areas with MarkX's prices are Addis Ababa's alone, for staff and for everybody.
    for zones in (ApiClient().get("/delivery/zones"), country.staff.get("/admin/delivery/zones")):
        assert [zone["code"] for zone in zones.json()] == ["bole"]


def test_a_part_of_addis_ababa_without_a_neighbourhood_is_no_place(country: Country) -> None:
    """D-113, in the new list: nothing stands there that nobody could choose."""
    make_zone(country.staff, "yeka", areas=())
    lideta = make_zone(country.staff, "lideta", areas=("Lideta One", "Lideta Two"))
    closed = make_zone(country.staff, "piassa", areas=("Piassa One",))
    off = country.staff.patch(
        f"/admin/delivery/areas/{lideta['areas'][0]['id']}", json={"is_active": False}
    )
    assert off.status_code == 200, off.text
    off = country.staff.patch(f"/admin/delivery/zones/{closed['id']}", json={"is_active": False})
    assert off.status_code == 200, off.text
    said = ApiClient().get("/delivery/places").json()["places"]
    assert sorted(p["name_en"] for p in said if p["in_en"] == "Addis Ababa") == [
        "Bole Medhanialem", "Lideta Two",
    ]  # fmt: skip


def test_an_address_says_its_place_and_whether_it_is_still_on_the_list(country: Country) -> None:
    """The checkout asks the API and no longer looks for the place in a list of its own."""
    buyer, address_id = country.buys_in("bole")
    (address,) = buyer.get("/me/addresses").json()
    assert (address["zone_code"], address["is_served"]) == ("bole", True)
    off = country.staff.patch(f"/admin/delivery/areas/{country.area_id}", json={"is_active": False})
    assert off.status_code == 200, off.text
    (address,) = buyer.get("/me/addresses").json()
    assert address["is_served"] is False
    add_to_cart(buyer, country.a128["id"])
    refused = quote(buyer, address_id, {"alpha": "seller_rider"})
    assert error_code(refused) == "address_not_served"


def test_a_town_that_is_not_on_the_list_is_typed_and_staff_put_it_there(
    country: Country, db: DbSession
) -> None:
    other = country.areas["other_oromia"]
    client = ApiClient()
    client.sign_in("0911666099")
    nameless = client.post("/me/addresses", json=address_body(other))
    assert (nameless.status_code, error_code(nameless)) == (422, "place_name_required")
    made = client.post("/me/addresses", json=address_body(other, place_name="  Melka  Guba "))
    assert made.json()["area_name_en"] == made.json()["town_name_am"] == "Melka Guba"
    assert (made.json()["zone_code"], made.json()["region_name_en"]) == ("other_oromia", "Oromia")
    # A name beside a town of the list is nothing.
    plain = client.post(
        "/me/addresses", json=address_body(country.areas["hawassa"], place_name="X")
    )
    assert (plain.json()["area_name_en"], plain.json()["place_name"]) == ("Hawassa", None)
    shop, shop_id = start_application(
        country.staff,
        "0911000077",
        tin="0000000077",
        town="other_oromia",
        place_name="melka guba",
    )
    say_deliveries(country.c, country.c_id, others=("transport", 200, 5))
    add_to_cart(client, country.c128["id"])
    order = place_it(client, made.json()["id"], {"tana": "transport"}).json()
    assert order["address"]["area_name_en"] == order["address"]["town_name_en"] == "Melka Guba"

    staff = country.staff
    typed = staff.get("/admin/delivery/places").json()["typed"]
    assert [(t["region"], t["addresses"], t["shops"], t["orders"]) for t in typed] == [
        ("oromia", 1, 1, 1)
    ]
    body = {"region": "oromia", "name_am": "መልካ ጉባ", "name_en": "Melka Guba", "other_names": "a, b"}
    added = staff.post("/admin/delivery/towns", json=body)
    assert added.status_code == 201, added.text
    assert (added.json()["addresses"], added.json()["shops"]) == (1, 1)
    assert added.json()["other_names"] == "a; b"
    address = next(a for a in client.get("/me/addresses").json() if a["id"] == made.json()["id"])
    assert (address["zone_code"], address["place_name"]) == ("melka_guba", None)
    assert address["area_name_am"] == "መልካ ጉባ"
    assert shop.get(f"/seller/{shop_id}/legal").json()["town"]["town_code"] == "melka_guba"
    # The order says what was written when it was placed.
    kept = client.get(f"/me/orders/{order['id']}").json()["address"]
    assert (kept["area_name_am"], kept["zone_code"]) == ("Melka Guba", "other_oromia")
    assert staff.get("/admin/delivery/places").json()["typed"] == []
    twice = staff.post("/admin/delivery/towns", json={**body, "name_en": "melka GUBA"})
    assert (twice.status_code, error_code(twice)) == (409, "town_exists")


def test_staff_correct_a_town_and_take_it_off_the_list(country: Country, db: DbSession) -> None:
    staff = country.staff
    town = next(
        t for t in staff.get("/admin/delivery/places").json()["towns"] if t["code"] == "gondar"
    )
    path = f"/admin/delivery/towns/{town['id']}"
    changed = staff.patch(path, json={"name_am": "ጐንደር", "name_en": "Gonder"})
    assert changed.status_code == 200, changed.text

    def places() -> dict[str, Any]:
        return {p["zone"]: p for p in ApiClient().get("/delivery/places").json()["places"]}

    assert (places()["gondar"]["name_am"], places()["gondar"]["name_en"]) == ("ጐንደር", "Gonder")
    buyer, _ = country.buys_in("gondar")
    assert staff.patch(path, json={"is_active": False}).status_code == 200
    assert "gondar" not in places()
    assert buyer.get("/me/addresses").json()[0]["is_served"] is False
    late = buyer.post("/me/addresses", json=address_body(country.areas["gondar"]))
    assert (late.status_code, error_code(late)) == (422, "area_unknown")
    assert db.scalars(select(AuditLog.action).where(AuditLog.target_type == "town")).all() == [
        "town.update", "town.update",
    ]  # fmt: skip
    # Addis Ababa's areas and prices have their own page; it stays on the list.
    addis = next(
        t for t in staff.get("/admin/delivery/places").json()["towns"] if t["code"] == "addis_ababa"
    )
    off = staff.patch(f"/admin/delivery/towns/{addis['id']}", json={"is_active": False})
    assert (off.status_code, error_code(off)) == (409, "town_has_prices")
    region = staff.patch(
        "/admin/delivery/regions/oromia", json={"name_am": "ኦሮሚያ ክልል", "name_en": "Oromia Region"}
    )
    assert region.status_code == 200, region.text
    assert places()["other_oromia"]["name_en"] == "Another place in Oromia Region"


def test_whoever_reads_the_amharic_reads_the_names_of_the_places_once(
    country: Country, db: DbSession
) -> None:
    said = [
        (one.in_database, one.am, one.where_en)
        for one in amharic_texts.every_text(db)
        if one.en in ("Hawassa", "Oromia", "Bole Medhanialem")
    ]
    places = "the names of the regions and towns"
    assert sorted(said, key=str) == [
        ("area:bole/Bole Medhanialem", "Bole Medhanialem (አማ)",
         "the names of the delivery zones and areas"),
        ("region:oromia", "ኦሮሚያ", places),
        ("town:hawassa", "ሀዋሳ", places),
    ]  # fmt: skip


def test_only_staff_who_set_prices_touch_the_places(country: Country, db: DbSession) -> None:
    support = staff_client(db, "0911000777", StaffRole.SUPPORT)
    for call in (
        support.get("/admin/delivery/places"),
        support.post(
            "/admin/delivery/towns", json={"region": "oromia", "name_am": "ሀ", "name_en": "A"}
        ),
        country.a.get("/admin/delivery/places"),
    ):
        assert call.status_code == 403, call.text
    # A town has no price of MarkX's: its zone is not among those that staff price.
    zone_id = db.scalar(text("select id from delivery_zones where code = 'hawassa'"))
    rate = country.staff.put(
        f"/admin/delivery/zones/{zone_id}/rates",
        json={"method": "seller_rider", "fee_santim": 1, "promised_hours": 1},
    )
    assert (rate.status_code, error_code(rate)) == (404, "zone_not_found")


# -- what a shop says, and what holds because of it --------------------------------------------------


def test_a_shop_that_says_nothing_keeps_what_held_in_addis_ababa_and_is_pick_up_only_elsewhere(
    country: Country,
) -> None:
    addis = country.a.get(f"/seller/{country.a_id}/delivery").json()
    assert (addis["said"], addis["own_town"], addis["other_towns"]) == (False, "markx", "none")
    tana = country.c.get(f"/seller/{country.c_id}/delivery").json()
    assert (tana["said"], tana["own_town"], tana["other_towns"]) == (False, "none", "none")
    offers = {o["store_slug"]: o for o in offers_in(country, "bole")}
    assert (offers["alpha"]["delivery_fee_santim"], offers["alpha"]["delivery_method"]) == (
        15_000,
        "seller_rider",
    )
    assert offers["tana"]["delivery_fee_santim"] is None
    # Although its product was put up for delivery only: nobody could have it otherwise.
    assert offers["tana"]["offers_shop_collection"] is True
    for place in ("hawassa", "bahir_dar"):
        assert {o["delivery_fee_santim"] for o in offers_in(country, place)} == {None}
    _, order = country.order("bahir_dar", country.c128, "tana", "shop_collection", pay="cash")
    assert order["delivery_total_santim"] == 0
    # A shop in Addis Ababa sends to no other town, and nothing can be ordered there.
    buyer, address_id = country.buys_in("hawassa")
    add_to_cart(buyer, country.a128["id"])
    refused = quote(buyer, address_id, {"alpha": "seller_rider"})
    assert (refused.status_code, error_code(refused)) == (409, "delivery_method_unavailable")
    assert refused.json()["error"]["details"]["methods"] == ["shop_collection"]


def offers_in(country: Country, place: str | None) -> list[dict[str, Any]]:
    params = {"zone": place, "variant_id": country.v128} if place else {"variant_id": country.v128}
    response = ApiClient().get(f"/catalog/products/{country.slug}/offers", params=params)
    assert response.status_code == 200, response.text
    return list(response.json()["offers"])


# Who sends what where: the price in birr and the days, or None. The town goes before its region, the
# region before the rest.
TERMS: list[tuple[dict[str, Any], dict[str, tuple[int, int] | None]]] = [
    (
        {"own": ("seller_rider", 60, 1), "others": ("transport", 250, 4)},
        {"bahir_dar": (60, 1), "gondar": (250, 4), "hawassa": (250, 4), "bole": (250, 4),
         "other_sidama": (250, 4)},
    ),
    (
        {"others": ("transport", 250, 4),
         "prices": {"region:amhara": (120, 2), "gondar": (90, 1), "region:tigray": None,
                    "addis_ababa": (150, 2)}},
        {"bahir_dar": None, "gondar": (90, 1), "mekelle": None, "bole": (150, 2), "hawassa": (250, 4)},
    ),
    (
        {"own_town": "none", "prices": {"region:sidama": (300, 5), "bole": None} | {},
         "to": "some"},
        {"bahir_dar": None, "hawassa": (300, 5), "other_sidama": (300, 5), "bole": None, "gondar": None},
    ),
]  # fmt: skip
TERMS[2][0]["prices"].pop("bole")


@pytest.mark.parametrize(("said", "holds"), TERMS)
def test_every_page_says_the_same_price_and_days_and_the_order_costs_that(
    country: Country, db: DbSession, said: dict[str, Any], holds: dict[str, Any]
) -> None:
    say_deliveries(country.c, country.c_id, **said)
    country.again(db)
    # Alone on the market, so that the card is the shop's own.
    db.execute(
        text("update offers set status = 'paused' where seller_id <> :own"), {"own": country.c_id}
    )
    country.again(db)
    for place, way in holds.items():
        fee, hours = (way[0] * 100, way[1] * 24) if way else (None, None)
        (offer,) = offers_in(country, place)
        assert (offer["delivery_fee_santim"], offer["delivery_promised_hours"]) == (fee, hours), (
            place
        )
        assert offer["total_santim"] == 1_800_000 + (fee or 0)
        assert offer["in_the_same_town"] is (place == "bahir_dar")
        found = ApiClient().get("/search", params={"q": "", "zone": place, "lang": "en"}).json()
        home = ApiClient().get("/search/home", params={"zone": place, "lang": "en"}).json()
        assert home["zone_code"] == found["zone_code"] == place
        for page in (found, home):
            (card,) = page["on_cards"]
            assert (card["door_fee_santim"], card["door_hours"]) == (fee, hours), place
            assert card["fetch_there"] is (way is None and place == "bahir_dar")
            assert card["not_sent_there"] is (way is None and place != "bahir_dar")
        assert found["delivered"] == (
            [{"product_id": country.product["id"], "total_santim": 1_800_000 + (fee or 0),
              "fastest_hours": hours}] if way else []
        )  # fmt: skip
        (row,) = ApiClient().get("/catalog/stores/tana/offers", params={"zone": place}).json()
        assert (row["delivery_fee_santim"], row["delivery_promised_hours"]) == (fee, hours), place

        buyer, address_id = country.buys_in(
            place, **({"place_name": "Somewhere"} if place.startswith("other_") else {})
        )
        add_to_cart(buyer, country.c128["id"])
        (group,) = buyer.get("/cart", params={"zone": place}).json()["groups"]
        ways = {
            o["method"]: o for o in group["delivery_options"] if o["method"] != "shop_collection"
        }
        if way is None:
            assert ways == {}, place
            continue
        ((method, option),) = ways.items()
        assert (option["fee_santim"], option["promised_hours"]) == (fee, hours)
        assert option["to_other_town"] is (place != "bahir_dar")
        order = place_it(buyer, address_id, {"tana": method}).json()
        part = order["seller_orders"][0]
        assert (part["delivery_fee_santim"], part["promised_hours"]) == (fee, hours), place
        assert order["grand_total_santim"] == 1_800_000 + (fee or 0)
        db.execute(
            text("update offers set status = 'active' where id = :id"), {"id": country.c128["id"]}
        )
        db.commit()


def test_what_a_shop_says_has_to_be_whole_and_no_dearer_than_markx_allows(country: Country) -> None:
    path = f"/seller/{country.c_id}/delivery"

    def said(**body: Any) -> str:
        response = country.c.put(path, json={"own_town": "none", "other_towns": "none", **body})
        assert response.status_code == 422, response.text
        return error_code(response)

    price = {"carrier": "transport", "fee_santim": 10_000, "days": 3}
    assert said(own_town="markx") == "no_markx_prices"
    assert said(own_town="shop") == "delivery_price_missing"
    assert said(own=price) == "delivery_price_missing"
    assert said(other_towns="all", carrier="transport") == "delivery_price_missing"
    assert said(other_towns="all", others=price) == "delivery_price_missing"
    some = {"other_towns": "some", "carrier": "transport"}
    assert said(**some) == "delivery_place_missing"
    assert said(**some, prices=[{"town": "hawassa"}]) == "delivery_place_missing"
    priced = {"fee_santim": 10_000, "days": 3}
    for wrong, code in (
        ([{"town": "nowhere", **priced}], "place_unknown"),
        ([{"town": "other_oromia", **priced}], "place_unknown"),
        ([{"town": "hawassa", "region": "sidama", **priced}], "place_unknown"),
        ([{"town": "bahir_dar", **priced}], "place_is_own_town"),
        ([{"town": "hawassa", **priced}, {"town": "hawassa"}], "place_twice"),
        ([{"town": "hawassa", "fee_santim": 5}], "delivery_price_missing"),
        ([{"town": "hawassa", "fee_santim": 300_100, "days": 3}], "delivery_fee_too_high"),
    ):
        assert said(**some, prices=wrong) == code, wrong
    dear = country.c.put(
        path,
        json={"own_town": "shop", "own": {**price, "fee_santim": 300_001}, "other_towns": "none"},
    )
    assert error_code(dear) == "delivery_fee_too_high"
    assert dear.json()["error"]["details"]["max_santim"] == 300_000
    assert country.c.get(path).json()["said"] is False


def test_staff_set_the_highest_price_and_what_is_above_it_is_no_way(
    country: Country, db: DbSession
) -> None:
    say_deliveries(
        country.c, country.c_id, own=("seller_rider", 80, 1), others=("transport", 500, 4)
    )
    country.staff.put("/admin/settings/delivery.max_fee_santim", json={"value": 30_000})
    fees = {p: offers_in(country, p) for p in ("bahir_dar", "hawassa")}
    of_tana = {p: next(o for o in rows if o["store_slug"] == "tana") for p, rows in fees.items()}
    assert of_tana["bahir_dar"]["delivery_fee_santim"] == 8_000
    assert of_tana["hawassa"]["delivery_fee_santim"] is None
    # The shop still reads what it said, and what is allowed; its buyers read what holds.
    own = country.c.get(f"/seller/{country.c_id}/delivery").json()
    assert (own["others"]["fee_santim"], own["max_fee_santim"]) == (50_000, 30_000)
    public = ApiClient().get("/catalog/stores/tana").json()["delivery"]
    assert (public["other_towns"], public["others"]) == ("none", None)
    assert public["own"]["fee_santim"] == 8_000
    # Its own page says the same, and that a price is too high.
    assert (own["buyers"], own["too_dear"]) == (public, True)
    country.staff.put("/admin/settings/delivery.max_fee_santim", json={"value": 50_000})
    again = country.c.get(f"/seller/{country.c_id}/delivery").json()
    assert (again["buyers"]["others"]["fee_santim"], again["too_dear"]) == (50_000, False)


def test_a_shop_saves_its_deliveries_also_after_staff_took_a_town_off_the_list(
    country: Country,
) -> None:
    named = {"hawassa": (0, 1), "gondar": (90, 2)}
    say_deliveries(
        country.c, country.c_id, own=("seller_rider", 80, 1), others=("transport", 200, 4),
        prices=named,
    )  # fmt: skip
    towns = country.staff.get("/admin/delivery/places").json()["towns"]
    gondar = next(t for t in towns if t["code"] == "gondar")
    country.staff.patch(f"/admin/delivery/towns/{gondar['id']}", json={"is_active": False})
    path = f"/seller/{country.c_id}/delivery"
    said = country.c.get(path).json()
    assert {p["town"]: p["on_the_list"] for p in said["prices"]} == {
        "hawassa": True, "gondar": False,
    }  # fmt: skip
    # Nobody reads of a town that nobody can choose.
    assert [p["town"] for p in said["buyers"]["prices"]] == ["hawassa"]
    body = {
        **{key: said[key] for key in ("own_town", "own", "other_towns", "carrier", "others")},
        "prices": [{k: p[k] for k in ("region", "town", "fee_santim", "days")}
                   for p in said["prices"]],
    }  # fmt: skip
    assert country.c.put(path, json=body).status_code == 200
    # Another shop cannot name it any more, nor this one once it has taken it out.
    body["prices"] = [p for p in body["prices"] if p["town"] == "hawassa"]
    assert country.c.put(path, json=body).status_code == 200
    body["prices"].append({"region": None, "town": "gondar", "fee_santim": 9_000, "days": 2})
    refused = country.c.put(path, json=body)
    assert (refused.status_code, error_code(refused)) == (422, "place_unknown")


def test_one_product_stays_in_the_town_or_at_the_shop(country: Country, db: DbSession) -> None:
    say_deliveries(
        country.c, country.c_id, own=("seller_rider", 60, 1), others=("transport", 250, 4)
    )

    def of_tana(place: str) -> dict[str, Any]:
        return next(o for o in offers_in(country, place) if o["store_slug"] == "tana")

    path = f"/seller/{country.c_id}/offers/{country.c128['id']}"
    assert country.c.patch(path, json={"own_town_only": True}).status_code == 200
    assert of_tana("bahir_dar")["delivery_fee_santim"] == 6_000
    assert of_tana("hawassa")["delivery_fee_santim"] is None
    assert of_tana("hawassa")["sent_to_other_towns"] is False
    only_here = {"delivers_by_seller_rider": False, "offers_shop_collection": True}
    assert country.c.patch(path, json=only_here).status_code == 200
    for place in ("bahir_dar", "hawassa"):
        offer = of_tana(place)
        assert (offer["delivery_fee_santim"], offer["offers_shop_collection"]) == (None, True)
        assert (offer["brought_in_own_town"], offer["sent_to_other_towns"]) == (False, False)


def test_what_comes_stands_first_then_what_is_fetched_in_the_same_town_then_the_rest(
    country: Country, db: DbSession
) -> None:
    say_deliveries(country.c, country.c_id, own_town="none", prices={"hawassa": (250, 4)})
    country.again(db)

    def order_of_offers(place: str) -> list[str]:
        return [o["store_slug"] for o in offers_in(country, place)]

    # Beta is the cheapest everywhere; it only hands over at its counter in Addis Ababa.
    assert order_of_offers("hawassa") == ["tana", "beta", "alpha"]
    assert order_of_offers("bahir_dar")[0] == "tana"
    assert order_of_offers("bole") == ["alpha", "beta", "tana"]
    # Products: only the other version, which nobody sends to Hawassa, is behind the first.
    from tests.factories import make_product  # another product of the shop in Addis Ababa

    other = make_product(country.staff, country.catalog, name_en="Galaxy S30 Ultra", name_am="ጋላክሲ")
    make_offer(country.a, country.a_id, other["variants"][0]["id"], price_santim=500_000)
    country.again(db)
    for asked in ({"sort": "price"}, {"sort": "newest"}, {"sort": "relevance"}, {"q": "galaxy"}):
        for place, first in (("hawassa", country.slug), ("bole", None)):
            found = ApiClient().get("/search", params={"zone": place, "lang": "en", **asked}).json()
            assert found["total"] == 2, asked
            if first:
                assert found["results"][0]["slug"] == first, (asked, place)
    home = ApiClient().get("/search/home", params={"zone": "hawassa", "lang": "en"}).json()
    assert [card["slug"] for card in home["others"]] == [country.slug, other["slug"]]
    facts = {fact["product_id"]: fact for fact in home["on_cards"]}
    assert facts[other["id"]]["not_sent_there"] is True


def test_two_places_that_are_not_on_the_list_are_two_towns(country: Country, db: DbSession) -> None:
    db.execute(
        text(
            "update sellers set place_name = 'Melka Guba', town_id ="
            " (select id from towns where code = 'other_oromia') where id = :id"
        ),
        {"id": country.c_id},
    )
    db.commit()
    say_deliveries(
        country.c, country.c_id, own=("seller_rider", 40, 1), others=("transport", 250, 4)
    )
    offer = next(o for o in offers_in(country, "other_oromia") if o["store_slug"] == "tana")
    assert (offer["delivery_fee_santim"], offer["in_the_same_town"]) == (25_000, False)
    assert offer["town_name_en"] == "Melka Guba"


# -- the price and the days are fixed when it is ordered ---------------------------------------------


def test_nobody_orders_at_a_price_or_for_days_that_they_did_not_read(
    country: Country, db: DbSession
) -> None:
    say_deliveries(country.c, country.c_id, others=("transport", 250, 3))
    buyer, address_id = country.buys_in("hawassa")
    add_to_cart(buyer, country.c128["id"])
    ways = {"tana": "transport"}
    read = quote(buyer, address_id, ways).json()
    assert (read["grand_total_santim"], read["cash_possible"]) == (1_825_000, False)
    group = read["groups"][0]
    assert (group["to_other_town"], group["town_name_en"]) == (True, "Bahir Dar")
    # In that minute the shop needs ten days: the total is the same, and it is refused all the same.
    say_deliveries(country.c, country.c_id, others=("transport", 250, 10))
    refused = place_it(buyer, address_id, ways, read=read)
    assert (refused.status_code, error_code(refused)) == (409, "delivery_changed")
    assert refused.json()["error"]["details"]["store_slugs"] == ["tana"]
    say_deliveries(country.c, country.c_id, others=("transport", 260, 3))
    assert error_code(place_it(buyer, address_id, ways, read=read)) == "delivery_changed"
    # A page from before MarkX sent what was read: then the total alone is compared.
    old = buyer.post(
        "/checkout",
        json={
            "address_id": address_id,
            "deliveries": [{"store_slug": "tana", "method": "transport"}],
            "payment_method": "telebirr",
            "expected_total_santim": read["grand_total_santim"],
            "idempotency_key": new_idempotency_key(),
        },
    )
    assert error_code(old) == "total_changed"
    placed = place_it(buyer, address_id, ways)
    assert placed.status_code == 201, placed.text
    # What was ordered stays as it was, whatever the shop says next.
    say_deliveries(country.c, country.c_id, own=("seller_rider", 1, 1))
    part = buyer.get(f"/me/orders/{placed.json()['id']}").json()["seller_orders"][0]
    assert (part["delivery_fee_santim"], part["promised_hours"]) == (26_000, 72)


def test_two_shops_that_change_places_are_noticed_although_the_total_is_the_same(
    country: Country,
) -> None:
    say_deliveries(country.a, country.a_id, own_town="markx", others=("transport", 100, 2))
    say_deliveries(country.c, country.c_id, others=("transport", 200, 2))
    buyer, address_id = country.buys_in("hawassa")
    for offer in (country.a256, country.c128):
        add_to_cart(buyer, offer["id"])
    ways = {"alpha": "transport", "tana": "transport"}
    read = quote(buyer, address_id, ways).json()
    say_deliveries(country.a, country.a_id, own_town="markx", others=("transport", 150, 2))
    say_deliveries(country.c, country.c_id, others=("transport", 150, 2))
    assert quote(buyer, address_id, ways).json()["grand_total_santim"] == read["grand_total_santim"]
    refused = place_it(buyer, address_id, ways, read=read)
    assert error_code(refused) == "delivery_changed"
    assert refused.json()["error"]["details"]["store_slugs"] == ["alpha", "tana"]


def test_what_a_bus_brings_is_not_paid_in_cash_also_by_a_guest(
    country: Country, db: DbSession
) -> None:
    say_deliveries(country.c, country.c_id, others=("transport", 250, 3))
    buyer, address_id = country.buys_in("hawassa")
    add_to_cart(buyer, country.c128["id"])
    cash = place_it(buyer, address_id, {"tana": "transport"}, pay="cash")
    assert (cash.status_code, error_code(cash)) == (422, "cash_not_by_transport")
    guest = ApiClient()
    add_to_cart(guest, country.c128["id"])
    details = {
        **address_body(country.areas["other_sidama"]), "place_name": "Shebedino",
        "phone": "0911777001", "phone2": "0922777001",
    }  # fmt: skip
    ways = [{"store_slug": "tana", "method": "transport"}]
    read = guest.post("/checkout/guest/quote", json={"guest": details, "deliveries": ways}).json()
    body = {
        "guest": details, "deliveries": ways, "expected_total_santim": read["grand_total_santim"],
        "read": [{"store_slug": "tana", "fee_santim": 25_000, "promised_hours": 72}],
    }  # fmt: skip
    key = new_idempotency_key()
    cash = guest.post(
        "/checkout/guest", json={**body, "payment_method": "cash", "idempotency_key": key}
    )
    assert error_code(cash) == "cash_not_by_transport"
    placed = guest.post(
        "/checkout/guest", json={**body, "payment_method": "telebirr", "idempotency_key": key}
    )
    assert placed.status_code == 201, placed.text
    tracked = _track(placed.json()["tracking_path"])
    assert (tracked["address"]["town_name_en"], tracked["address"]["region_name_en"]) == (
        "Shebedino",
        "Sidama",
    )
    # The second number is there for the shop that brings it, once it has accepted.
    part = tracked["seller_orders"][0]["id"]
    assert country.c.post(f"/seller/{country.c_id}/orders/{part}/confirm").status_code == 200
    shown = country.c.get(f"/seller/{country.c_id}/orders/{part}").json()
    assert (shown["buyer"]["phone"], shown["buyer"]["phone2"]) == ("+251911777001", "+251922777001")
    assert shown["delivery_area"]["town_name_en"] == "Shebedino"


# -- goods that travel -------------------------------------------------------------------------------


def _today() -> date:
    return datetime.now(ADDIS_ABABA).date()


def _in_days(days: int) -> str:
    return (_today() + timedelta(days=days)).isoformat()


def _packed(owner: ApiClient, seller_id: str, order: dict[str, Any]) -> tuple[str, str]:
    part = order["seller_orders"][0]["id"]
    base = f"/seller/{seller_id}/orders/{part}"
    for step in ("confirm", "ready"):
        assert owner.post(f"{base}/{step}").status_code == 200
    return part, base


BUS = {"courier_name": "Selam Bus", "courier_phone": "0911 22 33-44"}


@pytest.fixture
def by_bus(country: Country) -> tuple[Country, ApiClient, dict[str, Any], str, str]:
    """An order in Bahir Dar's shop from Hawassa, packed, to go by bus."""
    say_deliveries(
        country.c, country.c_id, own=("seller_rider", 60, 1), others=("transport", 250, 3)
    )
    buyer, order = country.order("hawassa", country.c128, "tana", "transport")
    part, base = _packed(country.c, country.c_id, order)
    return country, buyer, order, part, base


Sent = tuple[Country, ApiClient, dict[str, Any], str, str]


def test_with_whom_the_number_and_the_day_are_needed_and_the_buyer_reads_them(
    by_bus: Sent, db: DbSession
) -> None:
    country, buyer, order, _part, base = by_bus
    dispatch = f"{base}/dispatch"
    nothing = country.c.post(dispatch, json={"rider_name": "Abebe"})
    assert (nothing.status_code, error_code(nothing)) == (422, "way_details_missing")
    assert nothing.json()["error"]["details"]["missing"] == ["with_whom", "phone", "arrives_on"]
    for wrong, code in (
        ({**BUS, "arrives_on": _in_days(-1)}, "arrives_on_invalid"),
        ({**BUS, "arrives_on": _in_days(31)}, "arrives_on_invalid"),
        ({**BUS, "courier_phone": "call me", "arrives_on": _in_days(1)}, "courier_phone_invalid"),
    ):
        assert error_code(country.c.post(dispatch, json=wrong)) == code
    say_where_buyers_pay(country.c, country.c_id)
    before = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    assert (before["pay_to"], before["shipment"]["to_other_town"]) == (None, True)
    sent = country.c.post(dispatch, json={**BUS, "arrives_on": _in_days(2)})
    assert sent.status_code == 200, sent.text

    seen = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    way = seen["shipment"]
    assert (way["courier_name"], way["courier_phone"], way["arrives_on"]) == (
        "Selam Bus",
        "0911 22 33 44",
        _in_days(2),
    )
    assert (way["rider_name"], way["rider_phone"]) == (None, None)
    # Where to pay, now that the goods are on their way, and never before (D-087).
    assert seen["pay_to"]["account_number"] == "+251911000999"
    assert seen["handover_code"]
    # Whoever has the member's link sees with whom it goes, and neither the code nor the account.
    linked = _track(order["tracking_path"])["seller_orders"][0]
    assert linked["shipment"]["courier_name"] == "Selam Bus"
    assert (linked["pay_to"], linked["handover_code"]) == (None, None)
    # Nobody gets a link for a bus.
    assert db.scalar(select(RiderLink.id)) is None
    made = country.c.post(f"{base}/rider-link")
    assert (made.status_code, error_code(made)) == (409, "order_not_on_its_way")

    told = db.scalars(
        select(Notification).where(Notification.template == "order.sent_by_transport")
    ).one()
    assert told.params["arrives_on"] == _in_days(2)
    assert "order.sent_by_transport" in KEPT
    for lang, word in (("en", "It should arrive on"), ("am", "የሚደርሰው")):
        assert word in render_telegram(told.template, told.params, lang)
        # With whom it goes and the number stand on the page, not in a message.
        assert "Selam" not in str(told.params) + render_telegram(told.template, told.params, lang)
        assert render(told.template, told.params, lang)

    # The buyer looks at the goods, pays by phone, and tells the shop the code.
    early = country.c.post(f"{base}/payment", json={"method": "telebirr"})
    assert error_code(early) == "payment_not_recordable"
    handed = country.c.post(f"{base}/handover", json={"code": seen["handover_code"]})
    assert handed.status_code == 200, handed.text
    assert buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]["pay_to"]
    assert country.c.post(f"{base}/payment", json={"method": "telebirr"}).status_code == 200
    done = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]
    assert (done["status"], done["pay_to"]) == ("delivered", None)


def test_the_shops_own_driver_to_another_town_is_named_too_and_has_a_link_until_after_the_day(
    country: Country, db: DbSession
) -> None:
    say_deliveries(country.c, country.c_id, others=("seller_rider", 250, 6))
    _, order = country.order("hawassa", country.c128, "tana", "seller_rider", pay="cash")
    _part, base = _packed(country.c, country.c_id, order)
    named = {"rider_name": "Kebede", "rider_phone": "0922000111"}
    without = country.c.post(f"{base}/dispatch", json=named)
    assert without.json()["error"]["details"]["missing"] == ["arrives_on"]
    sent = country.c.post(f"{base}/dispatch", json={**named, "arrives_on": _in_days(5)})
    assert sent.status_code == 200, sent.text
    link = db.scalars(select(RiderLink)).one()
    assert link.expires_at == datetime.combine(
        _today() + timedelta(days=7), datetime.min.time(), ADDIS_ABABA
    )
    assert db.scalars(
        select(Notification.template).where(Notification.template.like("order.sent%"))
    ).all() == ["order.sent_to_another_town"]
    # Within one town nothing changed: no name is needed, and the link is one of 72 hours.
    _, near = country.order("bole", country.a128, "alpha", "seller_rider", pay="cash")
    _, base = _packed(country.a, country.a_id, near)
    assert country.a.post(f"{base}/dispatch", json={}).status_code == 200
    links = db.scalars(select(RiderLink).order_by(RiderLink.id)).all()
    assert links[1].expires_at - links[1].created_at == timedelta(hours=72)


def test_a_parcel_goes_out_again_with_somebody_else(by_bus: Sent, db: DbSession) -> None:
    country, buyer, order, _part, base = by_bus
    first = {**BUS, "arrives_on": _in_days(1)}
    assert country.c.post(f"{base}/dispatch", json=first).status_code == 200
    failed = country.c.post(f"{base}/delivery-failed", json={"reason": "The bus turned back"})
    assert failed.status_code == 200, failed.text
    again = {"courier_name": "Zemen", "courier_phone": "9022", "arrives_on": _in_days(3)}
    assert country.c.post(f"{base}/dispatch", json=again).status_code == 200
    way = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]["shipment"]
    assert (way["courier_name"], way["arrives_on"]) == ("Zemen", _in_days(3))
    went = [
        (e["rider_name"], e["rider_phone"])
        for e in country.c.get(base).json()["events"]
        if e["to_status"] == "out_for_delivery"
    ]
    assert went == [("Selam Bus", "0911 22 33 44"), ("Zemen", "9022")]


def test_the_bot_leads_to_the_page_where_it_is_written(by_bus: Sent, db: DbSession) -> None:
    from markx.telegram_bot import service as bot

    country, _, _, part, _ = by_bus
    seller_order = db.get_one(SellerOrder, part)
    (view,) = bot._views(db, [seller_order], "en")
    ((button,),) = bot._next_steps(view, "en", datetime.now(UTC))
    assert button["url"].endswith(f"/en/seller/{country.c_id}/orders/{part}")
    assert "callback_data" not in button


def test_nobody_asks_or_warns_before_the_day_on_which_it_should_arrive_is_over(
    by_bus: Sent, db: DbSession
) -> None:
    country, _buyer, order, _part, base = by_bus
    assert (
        country.c.post(f"{base}/dispatch", json={**BUS, "arrives_on": _in_days(6)}).status_code
        == 200
    )
    buyer_id = db.scalar(
        text("select buyer_user_id from orders where id = :id"), {"id": order["id"]}
    )
    midnight = datetime.combine(_today() + timedelta(days=7), datetime.min.time(), ADDIS_ABABA)

    def at(now: datetime) -> tuple[bool, int, int, int]:
        late = db.scalar(select(SellerOrder.id).where(stalled.stalled(db, now))) is not None
        return (
            late,
            desk.how_many_need_somebody(db, now)[0],
            service.open_order_count(db, buyer_id, now=now),
            service.ask_about_the_road(db, now=now),
        )

    # After 48 hours, when a parcel within one town would be asked about, and on the day itself.
    assert at(datetime.now(UTC) + timedelta(hours=49)) == (False, 0, 1, 0)
    assert at(midnight - timedelta(hours=1)) == (False, 0, 1, 0)
    assert at(midnight + timedelta(hours=23)) == (False, 0, 1, 0)
    # A day after it (PROVISIONAL P-180-2) the buyer is asked and staff see it.
    assert at(midnight + timedelta(hours=25)) == (True, 1, 0, 1)


def test_a_parcel_that_comes_back_from_another_town_has_the_days_of_the_way(
    by_bus: Sent, db: DbSession
) -> None:
    country, _, _, _, base = by_bus
    assert (
        country.c.post(f"{base}/dispatch", json={**BUS, "arrives_on": _in_days(1)}).status_code
        == 200
    )
    assert (
        country.c.post(f"{base}/delivery-failed", json={"reason": "Nobody came"}).status_code == 200
    )
    limit = settings_store.get_int(db, "orders.delivery_failed_limit_hours")

    def stuck(hours: int) -> bool:
        now = datetime.now(UTC) + timedelta(hours=hours)
        return db.scalar(select(SellerOrder.id).where(stalled.stalled(db, now))) is not None

    # Three days are promised for the way there, and as many are left for the way back.
    assert [stuck(limit + 1), stuck(limit + 71), stuck(limit + 73)] == [False, False, True]


def test_what_is_agreed_about_wrong_goods_has_the_days_of_the_way_too(
    by_bus: Sent, db: DbSession
) -> None:
    from markx.orders import settling
    from markx.trust.models import DisputeCase

    country, buyer, order, part, base = by_bus
    assert (
        country.c.post(f"{base}/dispatch", json={**BUS, "arrives_on": _in_days(1)}).status_code
        == 200
    )
    code = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]["handover_code"]
    assert country.c.post(f"{base}/handover", json={"code": code}).status_code == 200
    item = order["seller_orders"][0]["items"][0]["id"]
    whose = f"/me/orders/{order['id']}/seller-orders/{part}"
    said = buyer.post(
        f"{whose}/problem",
        json={
            "problem_type": "damaged", "description": "The screen is broken",
            "wish": "another_piece", "goods": {item: 1},
        },
    )  # fmt: skip
    assert said.status_code in (200, 201), said.text
    offered = country.c.post(f"{base}/problem/answer", json={"way": "another_piece"})
    assert offered.status_code == 200, offered.text
    number = buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]["problem"]["offer"][
        "number"
    ]
    yes = buyer.post(f"{whose}/problem/answer", json={"yes": True, "offer_number": number})
    assert yes.status_code == 200, yes.text
    case = db.scalars(select(DisputeCase)).one()
    # Five days to do it, and three for the way (PROVISIONAL P-180-5).
    assert case.do_by is not None
    assert case.settled_at is not None
    assert case.do_by - case.settled_at == settling.DO_WITHIN + timedelta(days=3)
    assert country.c.post(f"{base}/problem/done", json={}).status_code == 200
    db.expire_all()
    now = datetime.now(UTC)

    def moves(days: float) -> int:
        moved = settling.move_on(db, now + timedelta(days=days))
        db.rollback()
        return moved

    # The other piece is on its way for as long as the first was: only then does silence count.
    assert [moves(2.5), moves(4.9), moves(5.1)] == [0, 0, 1]

    def silent_at() -> datetime:
        for problem in (
            buyer.get(f"/me/orders/{order['id']}").json()["seller_orders"][0]["problem"],
            country.c.get(base).json()["problem"],
        ):
            days.append(datetime.fromisoformat(problem["silent_at"]))
        assert days[-1] == days[-2]
        return days[-1]

    # Both pages say the day on which it really counts as done (D-181): three days of the way, and
    # three without a word.
    days: list[datetime] = []
    case = db.scalars(select(DisputeCase)).one()
    assert case.said_done_at is not None
    assert silent_at() == case.said_done_at + timedelta(days=6)
    asked = now + timedelta(days=5.1)
    assert settling.move_on(db, asked) == 1
    db.commit()
    assert silent_at() == asked + timedelta(days=1)
    assert settling.move_on(db, silent_at() - timedelta(minutes=1)) == 0
    assert settling.move_on(db, silent_at() + timedelta(minutes=1)) == 1


def test_the_cart_names_the_product_that_keeps_the_others_in_the_shops_town(
    country: Country,
) -> None:
    say_deliveries(
        country.c, country.c_id, own=("seller_rider", 60, 1), others=("transport", 250, 3)
    )
    stays = make_offer(
        country.c, country.c_id, country.v256, price_santim=2_000_000, quantity=5,
        offers_shop_collection=True,
    )  # fmt: skip
    path = f"/seller/{country.c_id}/offers/{stays['id']}"
    assert country.c.patch(path, json={"own_town_only": True}).status_code == 200
    both = {"offers_shop_collection": True}
    assert (
        country.c.patch(f"/seller/{country.c_id}/offers/{country.c128['id']}", json=both)
    ).status_code == 200
    buyer = ApiClient()
    add_to_cart(buyer, country.c128["id"])
    add_to_cart(buyer, stays["id"])

    def cart(place: str) -> tuple[set[str], list[str]]:
        (group,) = buyer.get("/cart", params={"zone": place}).json()["groups"]
        ways = {one["method"] for one in group["delivery_options"]}
        return ways, [one["offer_id"] for one in group["items"] if one["stops_delivery"]]

    assert cart("bahir_dar") == ({"seller_rider", "shop_collection"}, [])
    # One parcel goes one way: the one that stays in the town is named, and not the other.
    assert cart("hawassa") == ({"shop_collection"}, [stays["id"]])
    assert buyer.delete(f"/cart/items/{stays['id']}").status_code in (200, 204)
    assert cart("hawassa") == ({"transport", "shop_collection"}, [])
    # Alone, nothing of the shop would come without it: nothing is named.
    assert buyer.delete(f"/cart/items/{country.c128['id']}").status_code in (200, 204)
    add_to_cart(buyer, stays["id"])
    assert cart("hawassa") == ({"shop_collection"}, [])
    # Where no place is said, nothing is worked out.
    (group,) = buyer.get("/cart").json()["groups"]
    assert (group["delivery_options"], group["items"][0]["stops_delivery"]) == (None, False)


def test_a_shop_reads_whether_its_buyers_know_where_to_pay(country: Country) -> None:
    path = f"/seller/{country.c_id}/delivery"
    assert country.c.get(path).json()["buyers_can_pay"] is False
    say_where_buyers_pay(country.c, country.c_id)
    assert country.c.get(path).json()["buyers_can_pay"] is True


# -- a shop that is far away -------------------------------------------------------------------------


def test_a_shop_seen_in_a_video_call_opens_and_its_page_says_how_it_was_seen(
    country: Country, db: DbSession
) -> None:
    owner, shop_id = start_application(
        country.staff, "0911000088", tin="0000000088", trade_name="Lalibela Crafts", town="gondar"
    )
    submit_application(owner, shop_id)
    waiting = country.staff.get(f"/admin/sellers/{shop_id}").json()
    assert waiting["legal"]["town"]["town_name_en"] == "Gondar"
    for document in waiting["documents"]:
        country.staff.post(
            f"/admin/sellers/{shop_id}/documents/{document['id']}/review",
            json={"decision": "accepted"},
        )
    body = {"verification_level": 2, "payout_account_name_matches": True}
    unseen = country.staff.post(f"/admin/sellers/{shop_id}/approve", json=body)
    assert unseen.json()["error"]["details"]["missing"] == ["shop_visited"]
    done = country.staff.post(
        f"/admin/sellers/{shop_id}/approve", json={**body, "seen": "video_call"}
    )
    assert done.status_code == 200, done.text
    assert (done.json()["seen_how"], done.json()["verification_level"]) == ("video_call", 2)
    page = ApiClient().get("/catalog/stores/lalibela-crafts").json()
    assert (page["seen_how"], page["seen_at"]) == ("video_call", done.json()["shop_visited_at"])
    assert (page["delivery"]["town_name_en"], page["delivery"]["own_town"]) == ("Gondar", "none")
    # It is told what to do first: it sends nowhere until it says so.
    steps = [step["key"] for step in owner.get(f"/seller/{shop_id}/first-steps").json()]
    assert "delivery" in steps
    say_deliveries(owner, shop_id, own=("seller_rider", 50, 1))
    after = {s["key"]: s["done"] for s in owner.get(f"/seller/{shop_id}/first-steps").json()}
    assert after["delivery"] is True

    # Later somebody of MarkX goes there: that is written in its place, and the log keeps both.
    path = f"/admin/sellers/{shop_id}/verification-level"
    call = country.staff.post(path, json={"level": 2, "reason": "Seen again", "seen": "video_call"})
    assert call.json()["shop_visited_at"] == done.json()["shop_visited_at"]
    visit = country.staff.post(path, json={"level": 2, "reason": "On a visit", "seen": "visit"})
    assert visit.json()["seen_how"] == "visit"
    assert visit.json()["shop_visited_at"] > done.json()["shop_visited_at"]
    log = db.scalars(
        select(AuditLog.after).where(AuditLog.target_id == shop_id).order_by(AuditLog.id)
    ).all()
    assert [entry["seen_how"] for entry in log if entry and "seen_how" in entry] == [
        "video_call", "visit",
    ]  # fmt: skip
    addis = [s["key"] for s in country.a.get(f"/seller/{country.a_id}/first-steps").json()]
    # Since D-182 a shop of Addis Ababa is asked it too, until it has said it.
    assert "delivery" in addis
    say_deliveries(country.a, country.a_id, own=("seller_rider", 90, 1))
    steps = country.a.get(f"/seller/{country.a_id}/first-steps").json()
    assert {s["key"]: s["done"] for s in steps}["delivery"] is True


def test_staff_put_a_shop_into_the_town_where_it_stands(country: Country, db: DbSession) -> None:
    path = f"/admin/sellers/{country.a_id}/town"
    support = staff_client(db, "0911000778", StaffRole.SUPPORT)
    assert support.put(path, json={"town": "hawassa"}).status_code == 403
    moved = country.staff.put(path, json={"town": "hawassa"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["delivery"]["town_name_en"] == "Hawassa"
    # MarkX's prices held for it because it stood in Addis Ababa: now it says its own.
    assert moved.json()["delivery"]["own_town"] == "none"
    assert {o["delivery_fee_santim"] for o in offers_in(country, "bole")} == {None}
    locked = country.a.patch(f"/seller/{country.a_id}/legal", json={"town": "addis_ababa"})
    assert error_code(locked) == "application_locked"


def test_an_application_says_the_town_and_can_correct_it(country: Country) -> None:
    owner, shop_id = start_application(
        country.staff, "0911000066", tin="0000000066", town="mekelle", trade_name="Yeha"
    )
    assert owner.get(f"/seller/{shop_id}/legal").json()["town"]["town_name_en"] == "Mekelle"
    typed = owner.patch(
        f"/seller/{shop_id}/legal", json={"town": "other_sidama", "place_name": "Shebedino"}
    )
    assert typed.json()["town"]["town_name_am"] == "Shebedino"
    unknown = owner.patch(f"/seller/{shop_id}/legal", json={"town": "atlantis"})
    assert (unknown.status_code, error_code(unknown)) == (422, "town_unknown")


# -- what staff see ----------------------------------------------------------------------------------


def test_staff_see_the_orders_whose_delivery_costs_more_than_the_goods(
    country: Country, db: DbSession
) -> None:
    db.execute(
        text("update offers set price_santim = 9000 where id = :id"), {"id": country.c128["id"]}
    )
    db.commit()
    say_deliveries(
        country.c, country.c_id, own=("seller_rider", 90, 1), others=("transport", 91, 3)
    )
    _, dear = country.order("hawassa", country.c128, "tana", "transport")
    country.order("bahir_dar", country.c128, "tana", "seller_rider")
    rows = country.staff.get("/admin/orders", params={"show": "dear_delivery"}).json()["orders"]
    assert [
        (row["order_code"], row["total_santim"], row["delivery_fee_santim"]) for row in rows
    ] == [(dear["code"], 18_100, 9_100)]
    # The fee is on the goods, and on nothing of the delivery.
    part = country.c.get(f"/seller/{country.c_id}/orders/{dear['seller_orders'][0]['id']}").json()
    assert part["estimated_fee_santim"] == 9_000 * part["fee_rate_bps"] // 10_000


def test_every_way_has_a_name_in_every_place_that_lists_them() -> None:
    from markx.delivery.models import DeliveryMode
    from markx.orders.schemas import DeliveryMethod

    assert set(DeliveryMethod.__args__) == {mode.value for mode in DeliveryMode}  # type: ignore[attr-defined]


def test_the_shipment_keeps_that_it_goes_to_another_town(country: Country, db: DbSession) -> None:
    say_deliveries(country.c, country.c_id, own=("transport", 30, 1), others=("transport", 91, 3))
    for place, far in (("hawassa", True), ("bahir_dar", False)):
        _, order = country.order(place, country.c128, "tana", "transport")
        shipment = db.scalars(
            select(Shipment).where(Shipment.seller_order_id == order["seller_orders"][0]["id"])
        ).one()
        assert (shipment.mode, shipment.to_other_town) == ("transport", far)
    assert not any(
        one for one in itertools.chain(db.scalars(select(Shipment.arrives_on))) if one is not None
    )
    db.execute(update(Shipment).values(arrives_on=None))
