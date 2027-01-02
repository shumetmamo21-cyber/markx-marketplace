"""What the redesigned browsing pages read (D-123, the founder's request of 11
December 2026, part 3).

- Every product card shows one offer's own price, shop, seller level and age,
  never the best of each from different shops, and the product's rating if it
  has one: `on_cards`, beside the results of a search. With a condition or a
  seller level chosen, the price is that of an offer that has it.
- The home page's three rows, popular, newly added and the best prices, in
  one call (`GET /search/shelves`), and the orders of the search they link to.
- The number of items in the cart, for the header (`GET /cart/count`):
  reading it changes nothing.
- The name of the shop behind each review and each shop's own photo, also of a
  shop that does not sell the product today: the page had only its short name
  in links ("bole-phone-house").
- A shop's own page draws the same cards: each of its offers says the
  product's rating and whether its price was confirmed lately.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole
from markx.catalog.models import Product, ProductVariant
from markx.core import settings_store
from markx.offers.models import Inventory, Offer
from markx.orders import service as orders
from markx.orders.models import Cart, CartItem
from markx.search import selectors
from markx.search import service as search
from markx.search.models import SearchDocument, SearchQuery
from markx.sellers.models import Seller, Store
from markx.trust.models import RatingSummary
from markx.worker.runner import run_once
from tests.api.test_pictures import _render, _upload
from tests.api.test_reviews import Bought
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, make_offer, make_product, staff_client
from tests.unit.test_images import phone_jpeg


class Shelf:
    """The bazaar's Samsung (Alpha 18,500, Beta 17,900) and three products of
    Alpha's alone, added after it: a Tecno, a Nokia and an Itel."""

    def __init__(self, db: DbSession) -> None:
        self.db = db
        self.bazaar = Bazaar(db)
        self.samsung = self.bazaar.product
        self.visitor = ApiClient()
        self.offers: dict[str, dict[str, Any]] = {}
        self.products: dict[str, dict[str, Any]] = {"samsung": self.samsung}
        for key, model, price in (
            ("tecno", "Tecno Spark 20", 1_200_000),
            ("nokia", "Nokia 3310", 300_000),
            ("itel", "Itel A70", 700_000),
        ):
            product = make_product(
                self.bazaar.staff, self.bazaar.catalog, model=model, name_am=f"{model} ስልክ",
                name_en=model, brand_id=None,
                variants=[{"attribute_values": {"storage": "128gb", "colour": "blue"}}],
            )  # fmt: skip
            self.products[key] = product
            self.offers[key] = make_offer(
                self.bazaar.a, self.bazaar.a_id, product["variants"][0]["id"], price_santim=price
            )
        self.refresh()

    def refresh(self) -> None:
        self.db.rollback()
        run_once(datetime.now(UTC), jobs=())

    def rebuild(self) -> None:
        """Every search document, as the worker leaves it after such a change."""
        self.db.rollback()
        search.rebuild_all(self.db)
        self.db.commit()

    def slug(self, key: str) -> str:
        return str(self.products[key]["slug"])

    def id(self, key: str) -> uuid.UUID:
        return uuid.UUID(str(self.products[key]["id"]))

    def find(self, q: str = "", **params: Any) -> dict[str, Any]:
        response = self.visitor.get("/search", params={"q": q, "lang": "en", **params})
        assert response.status_code == 200, response.text
        return dict(response.json())

    def found(self, **params: Any) -> list[str]:
        """Which of the four products a search finds, in its order."""
        keys = {self.slug(key): key for key in self.products}
        return [keys[card["slug"]] for card in self.find(**params)["results"]]

    def result(self, key: str, **params: Any) -> dict[str, Any]:
        cards = {card["slug"]: card for card in self.find(**params)["results"]}
        return dict(cards[self.slug(key)])

    def on_card(self, key: str, **params: Any) -> dict[str, Any]:
        """What the card of one product says beside the card itself."""
        rows = {row["product_id"]: row for row in self.find(**params)["on_cards"]}
        return dict(rows[str(self.id(key))])

    def change(self, offer: dict[str, Any], **values: Any) -> None:
        """One offer as it might be, without waiting for the worker."""
        self.db.rollback()
        self.db.execute(update(Offer).where(Offer.id == uuid.UUID(offer["id"])).values(**values))
        self.db.commit()

    def sell_out(self, offer: dict[str, Any]) -> None:
        self.db.rollback()
        self.db.execute(
            update(Inventory).where(Inventory.offer_id == uuid.UUID(offer["id"]))
            .values(on_hand=0)
        )  # fmt: skip
        self.db.commit()

    def level(self, seller_id: str, level: int) -> None:
        self.db.rollback()
        self.db.execute(
            update(Seller).where(Seller.id == uuid.UUID(seller_id))
            .values(verification_level=level)
        )  # fmt: skip
        self.db.commit()

    def sunk(self) -> datetime:
        """A moment so long ago that a price confirmed then has sunk."""
        days = settings_store.get_int(self.db, "offers.sink_after_days") + 1
        return datetime.now(UTC) - timedelta(days=days)

    def shelves(self) -> dict[str, Any]:
        response = self.visitor.get("/search/shelves", params={"lang": "en"})
        assert response.status_code == 200, response.text
        return dict(response.json())


@pytest.fixture
def shelf(db: DbSession) -> Shelf:
    return Shelf(db)


def _rate(db: DbSession, product_id: uuid.UUID, *stars: int) -> None:
    """A product's rating totals, as its published reviews would leave them."""
    db.rollback()
    db.add(
        RatingSummary(
            subject_type="product", subject_id=product_id, review_count=len(stars),
            rating_sum=sum(stars), **{f"count_{n}": stars.count(n) for n in range(1, 6)},
        )
    )  # fmt: skip
    db.commit()


# -- the card: the shop and the rating -------------------------------------------


def test_every_result_says_whose_price_it_is_and_how_it_is_rated(shelf: Shelf) -> None:
    found = shelf.find()
    assert found["total"] == 4
    # One row for every result, in the results' order, with exactly these facts.
    assert [row["product_id"] for row in found["on_cards"]] == [
        card["product_id"] for card in found["results"]
    ]
    assert shelf.on_card("samsung") == {
        "product_id": str(shelf.id("samsung")),
        "unit": "piece",
        # Beta's 17,900 is the lowest price in stock (`min_price_santim`).
        "price_santim": 1_790_000,
        # Alpha's costs 18,500, and its 256 GB 21,000: "from".
        "prices_differ": True,
        # Only where one shop's own product comes in sizes that cost more (D-209).
        "price_from": False,
        "price_is_fresh": True,
        "takes_orders": True,  # its shop is not away (D-171)
        "orders_from": None,
        "store_slug": "beta",
        "store_name": "Beta",
        "store_level": 2,
        "other_shops": 1,
        "variant_id": None,
        "is_digital": False,
        "door_fee_santim": None,
        "door_hours": None,
        # Said for a place only (D-180): nobody has named one here.
        "fetch_there": False,
        "not_sent_there": False,
        "rating_average": None,
        "rating_count": 0,
    }
    tecno = shelf.on_card("tecno")
    assert (tecno["store_name"], tecno["other_shops"], tecno["prices_differ"]) == (
        "Alpha", 0, False,
    )  # fmt: skip


def test_the_card_counts_the_shops_one_can_order_from(shelf: Shelf) -> None:
    """ "+1 shop" is an invitation: a shop that has none left does not count,
    and with "New" chosen neither does the one that sells a used one."""
    bazaar = shelf.bazaar

    def samsung(**params: Any) -> tuple[str, int, bool]:
        card = shelf.on_card("samsung", **params)
        return card["store_name"], card["other_shops"], card["prices_differ"]

    shelf.change(bazaar.b128, condition="used")
    shelf.rebuild()
    assert samsung() == ("Beta", 1, True)
    assert samsung(condition="used") == ("Beta", 0, False)
    assert samsung(condition="new") == ("Alpha", 0, True)  # 128 GB and 256 GB
    shelf.change(bazaar.a256, price_santim=1_850_000)
    assert samsung(condition="new") == ("Alpha", 0, False)
    shelf.sell_out(bazaar.b128)
    assert samsung() == ("Alpha", 0, False)
    shelf.sell_out(bazaar.a128)
    shelf.sell_out(bazaar.a256)
    # Nobody has it: the cheapest that still offers it, and no invitation.
    assert samsung() == ("Beta", 0, False)


def test_a_card_shows_one_shops_offer_never_the_best_of_two(shelf: Shelf, db: DbSession) -> None:
    """The price of one shop beside another's seller level, or beside "fresh"
    because another shop has just confirmed its own, would be a promise nobody
    made."""
    shelf.level(shelf.bazaar.a_id, 3)
    shelf.change(shelf.bazaar.b128, price_confirmed_at=shelf.sunk())
    shelf.rebuild()
    whole = shelf.result("samsung")
    # The product as a whole: a shop of level 3 sells it, and one price is fresh.
    assert (whole["best_seller_level"], whole["price_is_fresh"]) == (3, True)
    card = shelf.on_card("samsung")
    assert (card["price_santim"], card["store_name"]) == (1_790_000, "Beta")
    assert (card["store_level"], card["price_is_fresh"]) == (2, False)


def test_a_change_of_price_is_on_the_card_at_once_with_the_right_shop(shelf: Shelf) -> None:
    """The search document is rebuilt a little after a change. Until then the
    card must not say Alpha beside Beta's price of before."""
    bazaar = shelf.bazaar
    dearer = bazaar.b.patch(
        f"/seller/{bazaar.b_id}/offers/{bazaar.b128['id']}", json={"price_santim": 1_900_000}
    )
    assert dearer.status_code == 200, dearer.text
    assert shelf.result("samsung")["min_price_santim"] == 1_790_000  # not rebuilt yet
    card = shelf.on_card("samsung")
    assert (card["price_santim"], card["store_name"]) == (1_850_000, "Alpha")
    shelf.refresh()
    assert shelf.result("samsung")["min_price_santim"] == 1_850_000
    assert shelf.on_card("samsung") == card


@pytest.mark.parametrize(
    "kind",
    [
        {"made_to_order_days": 5},
        {
            "digital_delivery": "key", "delivers_by_seller_rider": False,
            "delivers_by_partner_courier": False, "offers_shop_collection": False,
        },
    ],
    ids=["made to order", "digital"],
)  # fmt: skip
def test_what_needs_no_stock_is_not_sold_out(shelf: Shelf, kind: dict[str, Any]) -> None:
    """D-114 and D-115: nothing on a shelf, and still it can be ordered."""
    shelf.sell_out(shelf.bazaar.b128)
    assert shelf.on_card("samsung")["store_name"] == "Alpha"
    shelf.change(shelf.bazaar.b128, **kind)
    shelf.rebuild()
    card = shelf.on_card("samsung")
    assert (card["price_santim"], card["store_name"]) == (1_790_000, "Beta")
    assert shelf.slug("samsung") in [c["slug"] for c in shelf.shelves()["best_prices"]]


def test_the_card_opens_the_version_its_price_is_for(shelf: Shelf, db: DbSession) -> None:
    """A product has several versions and its page opens with the first. Where
    the lowest price is another version's, the card says which one, so that
    the page opened from it shows that price."""
    bazaar = shelf.bazaar
    assert shelf.on_card("samsung")["variant_id"] is None  # Beta's 128 GB is the first
    shelf.change(bazaar.a256, price_santim=1_500_000)
    shelf.rebuild()
    card = shelf.on_card("samsung")
    assert (card["price_santim"], card["variant_id"]) == (1_500_000, bazaar.v256)
    page = shelf.visitor.get(
        f"/catalog/products/{shelf.slug('samsung')}/offers",
        params={"variant_id": card["variant_id"]},
    ).json()["offers"]
    assert (page[0]["price_santim"], page[0]["store_name"]) == (1_500_000, "Alpha")

    # A version taken away offers nothing, and the page opens with the next one.
    db.rollback()
    db.execute(
        update(ProductVariant).where(ProductVariant.id == uuid.UUID(bazaar.v128))
        .values(is_active=False)
    )  # fmt: skip
    db.commit()
    shelf.change(bazaar.a256, price_santim=2_100_000)
    shelf.rebuild()
    card = shelf.on_card("samsung")
    assert (card["price_santim"], card["store_name"], card["variant_id"]) == (
        2_100_000, "Alpha", None,
    )  # fmt: skip
    # Also when that one is sold out: never the version that is gone.
    shelf.sell_out(bazaar.a256)
    assert shelf.on_card("samsung")["variant_id"] is None


def test_the_card_knows_the_version_its_page_opens_with(shelf: Shelf) -> None:
    """A product's page opens with the first version, in their own order, that
    can be ordered now; when there is none, with the first of all. The card
    names a version exactly where its price is another one's."""
    bazaar = shelf.bazaar
    path = f"/catalog/products/{shelf.slug('samsung')}"

    def opens_with() -> str:
        """As the page works it out (`apps/web/src/lib/versions.ts`)."""
        versions = [v["id"] for v in shelf.visitor.get(path).json()["variants"] if v["is_active"]]
        offers = shelf.visitor.get(f"{path}/offers").json()["offers"]
        now = {offer["variant_id"] for offer in offers if offer["in_stock"]}
        return str(next((version for version in versions if version in now), versions[0]))

    def first(version: str) -> None:
        for variant in (bazaar.v128, bazaar.v256):
            shelf.db.rollback()
            shelf.db.execute(
                update(ProductVariant).where(ProductVariant.id == uuid.UUID(variant))
                .values(position=int(variant != version))
            )  # fmt: skip
            shelf.db.commit()

    assert (opens_with(), shelf.on_card("samsung")["variant_id"]) == (bazaar.v128, None)
    # The 256 GB in the first place, whichever version was made first.
    first(bazaar.v256)
    assert (opens_with(), shelf.on_card("samsung")["variant_id"]) == (bazaar.v256, bazaar.v128)
    first(bazaar.v128)
    # No 128 GB left: the page opens with the 256 GB by itself.
    shelf.sell_out(bazaar.a128)
    shelf.sell_out(bazaar.b128)
    assert (opens_with(), shelf.on_card("samsung")["variant_id"]) == (bazaar.v256, None)
    assert shelf.on_card("samsung")["price_santim"] == 2_100_000
    shelf.sell_out(bazaar.a256)
    assert (opens_with(), shelf.on_card("samsung")["variant_id"]) == (bazaar.v128, None)


def test_each_version_has_a_best_offer_of_its_own(shelf: Shelf) -> None:
    """The product page asks once for the offers of every version: what it
    shows of one is what asking for that version alone says."""
    bazaar = shelf.bazaar
    path = f"/catalog/products/{shelf.slug('samsung')}/offers"

    def offers(**query: str) -> list[dict[str, Any]]:
        listing = shelf.visitor.get(path, params=query)
        assert listing.status_code == 200, listing.text
        return list(listing.json()["offers"])

    def best(**query: str) -> dict[str, str]:
        return {o["id"]: o["default_reason"] for o in offers(**query) if o["is_default"]}

    a128, b128, a256 = (offer["id"] for offer in (bazaar.a128, bazaar.b128, bazaar.a256))
    assert best() == {b128: "lowest_price", a256: "lowest_price"}
    # Beta's shop can only be collected from: brought to Bole, both are Alpha's.
    delivered = "lowest_total_delivered"
    assert best(zone="bole") == {a128: delivered, a256: delivered}
    for query in ({}, {"zone": "bole"}):
        together = offers(**query)
        for version in (bazaar.v128, bazaar.v256):
            alone = offers(variant_id=version, **query)
            assert [o for o in together if o["variant_id"] == version] == alone, (version, query)
    # None is the best of a version that nobody can sell.
    shelf.sell_out(bazaar.a256)
    assert best() == {b128: "lowest_price"}
    assert len(offers()) == 3


# -- the card: what the buyer has chosen ------------------------------------------


def test_with_a_condition_chosen_the_price_is_one_of_that_condition(shelf: Shelf) -> None:
    """Beta's 17,900 is a used phone. Someone who looks for a new one sees,
    compares and sorts by Alpha's 18,500."""
    shelf.change(shelf.bazaar.b128, condition="used")
    shelf.change(shelf.offers["tecno"], price_santim=1_820_000)
    shelf.rebuild()

    assert shelf.result("samsung")["min_price_santim"] == 1_790_000
    assert shelf.result("samsung", condition="used")["min_price_santim"] == 1_790_000
    assert shelf.result("samsung", condition="new")["min_price_santim"] == 1_850_000
    for condition, shop, price in (("used", "Beta", 1_790_000), ("new", "Alpha", 1_850_000)):
        card = shelf.on_card("samsung", condition=condition)
        assert (card["store_name"], card["price_santim"]) == (shop, price), condition

    # "Up to 18,000": the used one is, a new one is not.
    assert "samsung" in shelf.found(max_price=1_800_000)
    assert shelf.found(condition="used", max_price=1_800_000) == ["samsung"]
    assert "samsung" not in shelf.found(condition="new", max_price=1_800_000)
    assert "samsung" in shelf.found(condition="new", min_price=1_840_000)
    # The Tecno costs 18,200: cheaper than a new Samsung, dearer than the used one.
    assert shelf.found(sort="price")[-2:] == ["samsung", "tecno"]
    assert shelf.found(sort="price", condition="new")[-2:] == ["tecno", "samsung"]
    # Sold a moment ago: there is no used one left to find.
    shelf.sell_out(shelf.bazaar.b128)
    assert shelf.found(condition="used") == []


def test_with_a_seller_level_chosen_the_price_is_such_a_shops(shelf: Shelf) -> None:
    shelf.level(shelf.bazaar.a_id, 3)
    shelf.rebuild()
    assert shelf.result("samsung", min_level=2)["min_price_santim"] == 1_790_000
    assert shelf.result("samsung", min_level=3)["min_price_santim"] == 1_850_000
    card = shelf.on_card("samsung", min_level=3)
    assert (card["store_name"], card["store_level"], card["price_santim"]) == (
        "Alpha", 3, 1_850_000,
    )  # fmt: skip
    assert "samsung" not in shelf.found(min_level=3, max_price=1_800_000)

    # Alpha has none left: a shop of level 3 offers it, and has it "out of
    # stock"; Beta's price is not shown for it.
    shelf.sell_out(shelf.bazaar.a128)
    shelf.sell_out(shelf.bazaar.a256)
    shelf.rebuild()
    result = shelf.result("samsung", min_level=3)
    assert (result["min_price_santim"], result["in_stock"]) == (None, False)
    card = shelf.on_card("samsung", min_level=3)
    assert (card["store_name"], card["price_santim"], card["price_is_fresh"]) == (
        "Alpha", None, False,
    )  # fmt: skip
    assert "samsung" not in shelf.found(min_level=3, in_stock=True)
    assert "samsung" in shelf.found(min_level=2, in_stock=True)
    # "Level 2 and up": a shop of level 3 is one of them.
    assert shelf.found(min_level=2, sort="price") == ["nokia", "itel", "tecno", "samsung"]
    assert shelf.on_card("tecno", min_level=2)["store_level"] == 3


def test_with_an_area_chosen_a_card_is_about_the_offer_that_costs_least_there(
    shelf: Shelf,
) -> None:
    """Beta's 17,900 is collected at the shop. Brought to Bole, Alpha's costs
    least: 18,500, and 150 for the rider. The card says Alpha's price beside
    Alpha's total, never Beta's."""

    def to_bole(**params: Any) -> tuple[str, int, int]:
        totals = {
            row["product_id"]: row["total_santim"]
            for row in shelf.find(zone="bole", **params)["delivered"]
        }
        card = shelf.on_card("samsung", zone="bole", **params)
        return card["store_name"], card["price_santim"], totals[card["product_id"]]

    assert shelf.on_card("samsung")["store_name"] == "Beta"
    assert to_bole() == ("Alpha", 1_850_000, 1_865_000)
    shelf.change(shelf.bazaar.b128, delivers_by_seller_rider=True)
    assert to_bole() == ("Beta", 1_790_000, 1_805_000)

    # In time, and of the condition asked for, or not at all.
    shelf.change(
        shelf.bazaar.b128, delivers_by_seller_rider=False, delivers_by_partner_courier=True,
        condition="used",
    )  # fmt: skip
    shelf.rebuild()
    assert to_bole() == ("Beta", 1_790_000, 1_810_000)
    assert to_bole(condition="new") == ("Alpha", 1_850_000, 1_865_000)
    slow = shelf.bazaar.staff.put(
        f"/admin/delivery/zones/{shelf.bazaar.zone['id']}/rates",
        json={"method": "partner_courier", "fee_santim": 20_000, "promised_hours": 72},
    )
    assert slow.status_code == 200, slow.text
    assert to_bole() == ("Beta", 1_790_000, 1_810_000)
    assert to_bole(max_delivery_hours=24) == ("Alpha", 1_850_000, 1_865_000)


def test_from_is_said_of_the_lowest_price_only(shelf: Shelf) -> None:
    """ "from 18,500" beside a price of 17,900 in another shop is not true."""
    assert shelf.on_card("samsung")["prices_differ"] is True  # Beta's, the lowest
    assert shelf.on_card("samsung", zone="bole")["prices_differ"] is False  # Alpha's
    shelf.change(shelf.bazaar.b128, delivers_by_seller_rider=True)
    assert shelf.on_card("samsung", zone="bole")["prices_differ"] is True
    # The dearer ones are sold out: 17,900 is the only price there is.
    shelf.sell_out(shelf.bazaar.a128)
    shelf.sell_out(shelf.bazaar.a256)
    assert shelf.on_card("samsung")["prices_differ"] is False


def test_the_total_to_the_door_stands_on_the_page_the_card_opens(shelf: Shelf) -> None:
    """Beta's 128 GB for 17,900 is collected at the shop and Alpha has no 128 GB
    left; Alpha's 256 GB for 21,000 comes to Bole. A card that said 17,900 and
    opened the 128 GB beside the total of the 256 GB would be about a phone
    that nobody brings there."""
    shelf.sell_out(shelf.bazaar.a128)
    shelf.rebuild()
    found = shelf.find(zone="bole")
    said = {row["product_id"]: row["total_santim"] for row in found["delivered"]}
    card = shelf.on_card("samsung", zone="bole")
    assert (card["price_santim"], card["variant_id"]) == (2_100_000, shelf.bazaar.v256)
    page = shelf.visitor.get(
        f"/catalog/products/{shelf.slug('samsung')}/offers",
        params={"variant_id": card["variant_id"], "zone": "bole"},
    ).json()["offers"]
    assert (page[0]["price_santim"], page[0]["total_santim"]) == (
        card["price_santim"], said[card["product_id"]],
    )  # fmt: skip


def test_with_an_area_chosen_prices_are_compared_as_the_cards_say_them(shelf: Shelf) -> None:
    """The Samsung costs 17,900 at Beta's shop and 18,500 brought to Bole, the
    Tecno 18,200 either way. Nobody brings the Nokia to Bole: it is the cheapest,
    and it stands after what comes (D-180)."""
    shelf.change(shelf.offers["tecno"], price_santim=1_820_000)
    shelf.change(shelf.offers["nokia"], delivers_by_seller_rider=False, offers_shop_collection=True)
    shelf.rebuild()
    assert shelf.found(sort="price")[-2:] == ["samsung", "tecno"]
    assert shelf.found(sort="price", zone="bole") == ["itel", "tecno", "samsung", "nokia"]
    assert "samsung" in shelf.found(max_price=1_800_000)
    assert "samsung" not in shelf.found(max_price=1_800_000, zone="bole")
    assert shelf.found(min_price=1_840_000, zone="bole") == ["samsung"]
    for params in ({}, {"sort": "price"}, {"sort": "price", "min_level": 2}):
        rows = shelf.find(zone="bole", **params)["on_cards"]
        assert len(rows) == 4
        if params:
            brought = [row for row in rows if row["door_hours"] is not None]
            assert rows[: len(brought)] == brought, params
            assert len(brought) == 3
            prices = [row["price_santim"] for row in brought]
            assert prices == sorted(prices), params
    # What nobody brings there keeps its lowest price, and no time.
    card = shelf.on_card("nokia", zone="bole")
    assert (card["price_santim"], card["door_hours"]) == (300_000, None)
    # The product's own lowest price stays what it was.
    assert shelf.result("samsung", zone="bole")["min_price_santim"] == 1_790_000

    # A courier brings Beta's to Bole too, for 800: 18,700 in all, where
    # Alpha's comes to 18,650. Compared is the price on the card, Alpha's.
    shelf.change(shelf.bazaar.b128, delivers_by_partner_courier=True)
    dear = shelf.bazaar.staff.put(
        f"/admin/delivery/zones/{shelf.bazaar.zone['id']}/rates",
        json={"method": "partner_courier", "fee_santim": 80_000, "promised_hours": 24},
    )
    assert dear.status_code == 200, dear.text
    card = shelf.on_card("samsung", zone="bole")
    assert (card["store_name"], card["price_santim"]) == ("Alpha", 1_850_000)
    assert "samsung" not in shelf.found(max_price=1_800_000, zone="bole")
    assert shelf.found(min_price=1_840_000, zone="bole") == ["samsung"]


def test_a_digital_item_needs_no_way_to_the_door(shelf: Shelf) -> None:
    """D-115: "Not delivered to your area" is not what a photo to download is."""
    shelf.change(
        shelf.offers["nokia"], digital_delivery="file", delivers_by_seller_rider=False,
        delivers_by_partner_courier=False, offers_shop_collection=False,
    )  # fmt: skip
    shelf.rebuild()
    assert {key: shelf.on_card(key, zone="bole")["is_digital"] for key in shelf.products} == {
        "samsung": False,
        "tecno": False,
        "nokia": True,
        "itel": False,
    }
    assert shelf.on_card("nokia")["is_digital"] is True


def test_the_hours_on_the_card_are_those_of_its_total(shelf: Shelf) -> None:
    """Two ways to Bole: the courier for 100 birr in three days, the rider for
    150 within a day. The cheaper total does not arrive within a day."""
    bazaar = shelf.bazaar
    shelf.change(shelf.offers["tecno"], delivers_by_partner_courier=True)
    cheap_and_slow = bazaar.staff.put(
        f"/admin/delivery/zones/{bazaar.zone['id']}/rates",
        json={"method": "partner_courier", "fee_santim": 10_000, "promised_hours": 72},
    )
    assert cheap_and_slow.status_code == 200, cheap_and_slow.text

    def tecno(**params: Any) -> tuple[int, int]:
        found = shelf.find(zone="bole", **params)
        [total] = [r for r in found["delivered"] if r["product_id"] == str(shelf.id("tecno"))]
        return total["total_santim"], shelf.on_card("tecno", zone="bole", **params)["door_hours"]

    assert tecno() == (1_210_000, 72)
    assert tecno(max_delivery_hours=24) == (1_215_000, 24)
    # The same price either way: the faster one.
    same = bazaar.staff.put(
        f"/admin/delivery/zones/{bazaar.zone['id']}/rates",
        json={"method": "partner_courier", "fee_santim": 15_000, "promised_hours": 72},
    )
    assert same.status_code == 200, same.text
    assert tecno() == (1_215_000, 24)


def test_the_card_names_the_shop_whose_price_it_shows_after_every_change(
    shelf: Shelf, db: DbSession
) -> None:
    b128 = uuid.UUID(shelf.bazaar.b128["id"])
    a128 = uuid.UUID(shelf.bazaar.a128["id"])

    # Beta's last one is sold: the price on the card is Alpha's, and so is the name.
    db.rollback()
    db.execute(
        update(Inventory).where(Inventory.offer_id == b128).values(reserved=Inventory.on_hand)
    )
    db.commit()
    assert shelf.on_card("samsung")["store_name"] == "Alpha"

    # Back in stock, but Beta is paused for an unpaid bill (D-116): not named.
    db.execute(update(Inventory).where(Inventory.offer_id == b128).values(reserved=0))
    db.commit()
    assert shelf.on_card("samsung")["store_name"] == "Beta"
    beta = uuid.UUID(shelf.bazaar.b_id)
    db.execute(update(Seller).where(Seller.id == beta).values(bill_paused_at=datetime.now(UTC)))
    db.commit()
    assert shelf.on_card("samsung")["store_name"] == "Alpha"

    # Suspended, or below the level that may publish: not named either.
    db.execute(
        update(Seller).where(Seller.id == beta).values(bill_paused_at=None, status="suspended")
    )
    db.commit()
    assert shelf.on_card("samsung")["store_name"] == "Alpha"
    db.execute(
        update(Seller).where(Seller.id == beta).values(status="active", verification_level=0)
    )
    db.commit()
    assert shelf.on_card("samsung")["store_name"] == "Alpha"

    # Nothing in stock anywhere: the cheapest shop that still offers it.
    db.execute(update(Seller).where(Seller.id == beta).values(verification_level=2))
    db.execute(update(Inventory).values(reserved=Inventory.on_hand))
    db.commit()
    assert shelf.on_card("samsung")["store_name"] == "Beta"

    # No shop offers it at all: no name, never a made-up one.
    db.execute(update(Offer).values(status="paused"))
    db.commit()
    card = shelf.on_card("samsung")
    assert (card["store_name"], card["store_slug"]) == (None, None)
    assert a128 != b128


def test_two_shops_with_the_same_price_are_told_apart_as_on_the_product_page(
    shelf: Shelf, db: DbSession
) -> None:
    """A price confirmed lately before one that has sunk, then the higher
    seller level, then the price confirmed last (the product page's order)."""
    db.rollback()
    a128, b128 = uuid.UUID(shelf.bazaar.a128["id"]), uuid.UUID(shelf.bazaar.b128["id"])
    now = datetime.now(UTC)

    def confirmed(offer_id: uuid.UUID, days_ago: float) -> None:
        db.execute(
            update(Offer).where(Offer.id == offer_id)
            .values(price_santim=1_790_000, price_confirmed_at=now - timedelta(days=days_ago))
        )  # fmt: skip
        db.commit()

    def first_on_the_page() -> str:
        offers = shelf.visitor.get(
            f"/catalog/products/{shelf.slug('samsung')}/offers",
            params={"variant_id": shelf.bazaar.v128},
        ).json()["offers"]
        return str(offers[0]["store_name"])

    confirmed(a128, 1)
    confirmed(b128, 2)
    assert shelf.on_card("samsung")["store_name"] == first_on_the_page() == "Alpha"
    confirmed(b128, 0.5)
    assert shelf.on_card("samsung")["store_name"] == first_on_the_page() == "Beta"
    alpha = uuid.UUID(shelf.bazaar.a_id)
    db.execute(update(Seller).where(Seller.id == alpha).values(verification_level=3))
    db.commit()
    assert shelf.on_card("samsung")["store_name"] == first_on_the_page() == "Alpha"
    sunk = settings_store.get_int(db, "offers.sink_after_days") + 1
    confirmed(a128, sunk)
    assert shelf.on_card("samsung")["store_name"] == first_on_the_page() == "Beta"


def test_the_rating_on_the_card_is_the_product_pages_own(shelf: Shelf, db: DbSession) -> None:
    _rate(db, shelf.id("tecno"), 5, 4, 4)
    card = shelf.on_card("tecno")
    assert (card["rating_average"], card["rating_count"]) == (4.33, 3)
    page = shelf.visitor.get(f"/catalog/products/{shelf.slug('tecno')}/reviews").json()["summary"]
    assert (page["average"], page["count"]) == (4.33, 3)
    # Nobody has rated the others: no stars are made up for them.
    assert shelf.on_card("nokia")["rating_average"] is None


def test_the_card_counts_the_reviews_of_products_merged_into_it(
    shelf: Shelf, db: DbSession
) -> None:
    """Staff merge a duplicate, then that one into the Tecno: the Tecno's page
    has the reviews of all three, and so has its card."""
    _rate(db, shelf.id("tecno"), 5)
    _rate(db, shelf.id("itel"), 2, 3)
    _rate(db, shelf.id("nokia"), 1)
    for merged, survivor in (("nokia", "itel"), ("itel", "tecno")):
        db.execute(
            update(Product)
            .where(Product.id == shelf.id(merged))
            .values(status="merged", merged_into_id=shelf.id(survivor))
        )
    db.commit()
    card = shelf.on_card("tecno")
    assert (card["rating_average"], card["rating_count"]) == (2.75, 4)
    page = shelf.visitor.get(f"/catalog/products/{shelf.slug('tecno')}/reviews").json()["summary"]
    assert (page["average"], page["count"]) == (2.75, 4)


def test_the_cards_on_a_shops_own_page_say_it_too(shelf: Shelf, db: DbSession) -> None:
    def alphas() -> dict[str, tuple[Any, ...]]:
        response = shelf.visitor.get("/catalog/stores/alpha/offers", params={"lang": "en"})
        assert response.status_code == 200, response.text
        return {
            row["id"]: (row["price_is_fresh"], row["rating_average"], row["rating_count"])
            for row in response.json()
        }

    tecno, nokia = shelf.offers["tecno"]["id"], shelf.offers["nokia"]["id"]
    # Nobody has rated them, and Alpha has just named its prices.
    assert (alphas()[tecno], alphas()[nokia]) == ((True, None, 0), (True, None, 0))
    _rate(db, shelf.id("tecno"), 5, 4, 4)
    shelf.change(shelf.offers["nokia"], price_confirmed_at=shelf.sunk())
    assert (alphas()[tecno], alphas()[nokia]) == ((True, 4.33, 3), (False, None, 0))
    # As the product's card everywhere else says it.
    for key in ("tecno", "nokia"):
        card = shelf.on_card(key)
        said = (card["price_is_fresh"], card["rating_average"], card["rating_count"])
        assert alphas()[shelf.offers[key]["id"]] == said


def test_typing_asks_for_names_only(shelf: Shelf, monkeypatch: pytest.MonkeyPatch) -> None:
    """A suggestion shows a name: the shops and ratings are not looked up for it."""

    def facts(*_: Any, **__: Any) -> None:
        raise AssertionError("the facts of the cards were read for a suggestion")

    monkeypatch.setattr(selectors, "card_facts", facts)
    found = shelf.visitor.get("/search/suggest", params={"q": "sams", "lang": "en"})
    assert [row["slug"] for row in found.json()] == [shelf.slug("samsung")]


def test_did_you_mean_cards_say_it_too(shelf: Shelf) -> None:
    found = shelf.find("samsung refrigerator")
    assert found["results"] == []
    offered = [card["product_id"] for card in found["did_you_mean"]]
    assert offered
    assert [row["product_id"] for row in found["on_cards"]] == offered


# -- the home page's rows ----------------------------------------------------------


def test_the_three_rows_of_the_home_page(shelf: Shelf, db: DbSession) -> None:
    db.rollback()
    db.execute(
        update(SearchDocument).where(SearchDocument.product_id == shelf.id("nokia"))
        .values(popularity=7)
    )  # fmt: skip
    db.commit()
    found = shelf.shelves()
    assert set(found) == {"popular", "newest", "best_prices", "on_cards"}
    # Popular: the most sold first, then what more shops sell (two sell the
    # Samsung), then the lower price.
    assert [card["slug"] for card in found["popular"]] == [
        shelf.slug(key) for key in ("nokia", "samsung", "itel", "tecno")
    ]
    # Newly added: the product added last first.
    assert [card["slug"] for card in found["newest"]] == [
        shelf.slug(key) for key in ("itel", "nokia", "tecno", "samsung")
    ]
    # The best prices: the lowest price in stock first.
    assert [card["slug"] for card in found["best_prices"]] == [
        shelf.slug(key) for key in ("nokia", "itel", "tecno", "samsung")
    ]
    # Each product's shop and rating once, however many rows show it.
    ids = [row["product_id"] for row in found["on_cards"]]
    assert sorted(ids) == sorted(str(shelf.id(key)) for key in shelf.products)
    assert len(ids) == len(set(ids))


def test_the_rows_speak_the_language_asked_for(shelf: Shelf) -> None:
    amharic = shelf.visitor.get("/search/shelves", params={"lang": "am"}).json()
    for row in ("popular", "newest", "best_prices"):
        assert "Tecno Spark 20 ስልክ" in [card["name"] for card in amharic[row]], row
    assert "Tecno Spark 20" in [card["name"] for card in shelf.shelves()["newest"]]


def test_popular_goes_on_where_see_all_begins(shelf: Shelf, db: DbSession) -> None:
    """After what has sold and how many shops sell it: a fresh price before
    one that has sunk, then the higher seller level, then the lower price. And
    "See all" (the search without words) is the same list, only longer."""
    db.rollback()
    now = datetime.now(UTC)
    for key, level, confirmed in (
        ("tecno", 3, now), ("itel", 2, now), ("nokia", 3, shelf.sunk()), ("samsung", 2, now),
    ):  # fmt: skip
        db.execute(
            update(SearchDocument).where(SearchDocument.product_id == shelf.id(key))
            .values(best_seller_level=level, freshest_price_at=confirmed)
        )  # fmt: skip
    db.commit()

    def both() -> list[str]:
        row = [card["slug"] for card in shelf.shelves()["popular"]]
        assert row == [card["slug"] for card in shelf.find(in_stock=True)["results"]]
        return [key for slug in row for key in shelf.products if shelf.slug(key) == slug]

    # Two shops sell the Samsung; the Nokia's price is old, the Itel's the lower.
    assert both() == ["samsung", "tecno", "itel", "nokia"]
    db.execute(
        update(SearchDocument).where(SearchDocument.product_id == shelf.id("itel"))
        .values(best_seller_level=3)
    )  # fmt: skip
    db.commit()
    assert both() == ["samsung", "itel", "tecno", "nokia"]
    db.execute(
        update(SearchDocument).where(SearchDocument.product_id == shelf.id("nokia"))
        .values(popularity=1)
    )  # fmt: skip
    db.commit()
    assert both() == ["nokia", "samsung", "itel", "tecno"]
    # What nobody can order now is not popular, and comes last without words.
    for offer in (shelf.bazaar.a128, shelf.bazaar.a256, shelf.bazaar.b128):
        shelf.sell_out(offer)
    shelf.rebuild()
    assert "samsung" not in both()
    assert shelf.found()[-1] == "samsung"


def test_newly_added_counts_from_the_day_a_shop_first_offered_it(
    shelf: Shelf, db: DbSession
) -> None:
    """Staff may write a product's page months before anyone sells it. For the
    buyer it is new on the day it can first be bought; a second shop that
    offers it later does not make it new again."""
    db.rollback()
    now = datetime.now(UTC)
    for days, key in enumerate(("tecno", "nokia", "itel", "samsung")):
        # The page: the Tecno's is the oldest, and the one changed first.
        db.execute(
            update(Product).where(Product.id == shelf.id(key))
            .values(
                created_at=now - timedelta(days=90 - days),
                updated_at=now - timedelta(days=50 - days),
            )
        )  # fmt: skip
        offers = select(ProductVariant.id).where(ProductVariant.product_id == shelf.id(key))
        db.execute(
            update(Offer).where(Offer.variant_id.in_(offers))
            .values(created_at=now - timedelta(days=days), updated_at=now + timedelta(days=days))
        )  # fmt: skip
    db.commit()
    shelf.change(shelf.bazaar.b128, created_at=now)  # Beta began today
    order = ["tecno", "nokia", "itel", "samsung"]
    assert [card["slug"] for card in shelf.shelves()["newest"]] == [
        shelf.slug(key) for key in order
    ]
    assert shelf.found(sort="newest") == order


def test_a_best_price_is_one_its_own_shop_has_confirmed_lately(shelf: Shelf, db: DbSession) -> None:
    """Beta's 17,900 was last confirmed long ago. That Alpha confirmed its
    18,500 today says nothing about it."""

    def best() -> list[str]:
        return [card["slug"] for card in shelf.shelves()["best_prices"]]

    assert shelf.slug("samsung") in best()
    shelf.change(shelf.bazaar.b128, price_confirmed_at=shelf.sunk())
    shelf.rebuild()
    assert shelf.slug("samsung") not in best()
    # The same number of days as on the product page: the setting's.
    days = settings_store.get_int(db, "offers.sink_after_days")
    settings_store.set_setting(db, "offers.sink_after_days", days + 2)
    db.commit()
    assert shelf.slug("samsung") in best()
    assert shelf.on_card("samsung")["price_is_fresh"] is True
    # Beta paused for an unpaid bill (D-116), before the worker has noticed.
    db.execute(
        update(Seller).where(Seller.id == uuid.UUID(shelf.bazaar.b_id))
        .values(bill_paused_at=datetime.now(UTC))
    )  # fmt: skip
    db.commit()
    assert shelf.slug("samsung") not in best()


def test_a_shop_that_has_none_left_confirms_no_best_price(shelf: Shelf) -> None:
    """Beta's price is an old one. Alpha asks the same and confirmed it today,
    but has sold its last: nobody can buy at a price that was confirmed."""
    alpha, beta = shelf.bazaar.a128, shelf.bazaar.b128
    shelf.change(beta, price_confirmed_at=shelf.sunk())
    shelf.change(alpha, price_santim=1_790_000)
    shelf.rebuild()
    best = [card["slug"] for card in shelf.shelves()["best_prices"]]
    assert shelf.slug("samsung") in best  # while Alpha has some
    shelf.sell_out(alpha)
    shelf.rebuild()
    assert shelf.on_card("samsung")["store_name"] == "Beta"
    best = [card["slug"] for card in shelf.shelves()["best_prices"]]
    assert shelf.slug("samsung") not in best


def test_of_two_equal_best_prices_the_one_that_sells_more_comes_first(
    shelf: Shelf, db: DbSession
) -> None:
    for sold in (("nokia", "itel"), ("itel", "nokia")):
        db.rollback()
        for popularity, key in enumerate(reversed(sold)):
            db.execute(
                update(SearchDocument).where(SearchDocument.product_id == shelf.id(key))
                .values(popularity=popularity, min_price_santim=300_000)
            )  # fmt: skip
            db.execute(
                update(Offer).where(Offer.id == uuid.UUID(shelf.offers[key]["id"]))
                .values(price_santim=300_000)
            )  # fmt: skip
        db.commit()
        assert [card["slug"] for card in shelf.shelves()["best_prices"]][:2] == [
            shelf.slug(key) for key in sold
        ]


def test_the_rows_show_only_what_can_be_bought_now(shelf: Shelf, db: DbSession) -> None:
    db.rollback()
    itel = uuid.UUID(shelf.offers["itel"]["id"])
    db.execute(update(Inventory).where(Inventory.offer_id == itel).values(on_hand=0))
    # A price nobody has confirmed for long is not called a best price.
    nokia = uuid.UUID(shelf.offers["nokia"]["id"])
    sunk = datetime.now(UTC) - timedelta(
        days=settings_store.get_int(db, "offers.sink_after_days") + 1
    )
    db.execute(update(Offer).where(Offer.id == nokia).values(price_confirmed_at=sunk))
    db.execute(
        update(SearchDocument).where(SearchDocument.product_id == shelf.id("itel"))
        .values(in_stock=False, min_price_santim=None)
    )  # fmt: skip
    db.execute(
        update(SearchDocument).where(SearchDocument.product_id == shelf.id("nokia"))
        .values(freshest_price_at=sunk)
    )  # fmt: skip
    db.commit()
    found = shelf.shelves()
    for row in ("popular", "newest", "best_prices"):
        assert shelf.slug("itel") not in [card["slug"] for card in found[row]], row
    assert [card["slug"] for card in found["best_prices"]] == [
        shelf.slug("tecno"), shelf.slug("samsung"),
    ]  # fmt: skip
    # It is still newly added and may still be popular: its card says how old
    # the price is.
    assert shelf.slug("nokia") in [card["slug"] for card in found["newest"]]


def test_a_product_taken_down_leaves_the_rows_at_once(shelf: Shelf, db: DbSession) -> None:
    db.rollback()
    db.execute(update(Product).where(Product.id == shelf.id("itel")).values(status="archived"))
    db.commit()
    found = shelf.shelves()
    for row in ("popular", "newest", "best_prices"):
        assert shelf.slug("itel") not in [card["slug"] for card in found[row]], row
    assert str(shelf.id("itel")) not in [row["product_id"] for row in found["on_cards"]]


def test_a_row_has_at_most_twelve_products_and_an_empty_shop_has_three_empty_rows(
    db: DbSession,
) -> None:
    visitor = ApiClient()
    empty = visitor.get("/search/shelves").json()
    assert empty == {"popular": [], "newest": [], "best_prices": [], "on_cards": []}
    bazaar = Bazaar(db)
    for number in range(13):
        product = make_product(
            bazaar.staff, bazaar.catalog, model=f"N{number}", name_am=f"ስልክ {number}",
            name_en=f"Phone {number}", brand_id=None,
            variants=[{"attribute_values": {"storage": "128gb", "colour": "blue"}}],
        )  # fmt: skip
        make_offer(
            bazaar.a, bazaar.a_id, product["variants"][0]["id"], price_santim=100_000 + number
        )
    db.rollback()
    run_once(datetime.now(UTC), jobs=())
    found = visitor.get("/search/shelves").json()
    assert [len(found[row]) for row in ("popular", "newest", "best_prices")] == [12, 12, 12]


@pytest.mark.usefixtures("frozen_minute")
def test_the_home_page_is_one_request_of_the_searching_limit(shelf: Shelf, db: DbSession) -> None:
    """Many phones share one network address: the home page counts once, as
    its one search did before, and is refused like any search past the limit."""
    db.rollback()
    settings_store.set_setting(db, "search.requests_per_ip_per_minute", 10)
    db.commit()
    # What is counted is per address: another one than the shelf's own visits.
    visitor = ApiClient(ip="203.0.113.77")
    answers = [visitor.get("/search/shelves").status_code for _ in range(6)]
    # The searches of the same address count together with it.
    answers += [visitor.get("/search").status_code for _ in range(5)]
    assert answers == [200] * 10 + [429]
    assert visitor.get("/search/shelves").status_code == 429
    assert (
        db.scalar(select(func.count()).select_from(SearchQuery)) == 0
    )  # nothing typed, nothing logged


def test_a_first_offer_taken_away_does_not_make_an_old_product_new(shelf: Shelf) -> None:
    now = datetime.now(UTC)
    for offer in (shelf.bazaar.a128, shelf.bazaar.a256):
        shelf.change(offer, created_at=now - timedelta(days=60), status="removed")
    shelf.change(shelf.bazaar.b128, created_at=now + timedelta(minutes=1))
    shelf.rebuild()
    assert shelf.found(sort="newest")[-1] == "samsung"
    assert shelf.shelves()["newest"][-1]["slug"] == shelf.slug("samsung")


def test_the_order_does_not_change_what_is_found(shelf: Shelf) -> None:
    """Also a product that no shop has ever offered."""
    make_product(
        shelf.bazaar.staff, shelf.bazaar.catalog, model="Oppo A18", name_am="Oppo A18 ስልክ",
        name_en="Oppo A18", brand_id=None,
        variants=[{"attribute_values": {"storage": "128gb", "colour": "blue"}}],
    )  # fmt: skip
    shelf.refresh()
    for sort in ("relevance", "newest", "price", "freshness"):
        found = shelf.find(sort=sort)
        assert (found["total"], len(found["results"])) == (5, 5), sort


def test_newest_first_is_an_order_of_the_search_too(shelf: Shelf, db: DbSession) -> None:
    assert shelf.found(sort="newest") == ["itel", "nokia", "tecno", "samsung"]
    # What is in stock comes first, as when sorted by price.
    db.rollback()
    db.execute(
        update(SearchDocument).where(SearchDocument.product_id == shelf.id("itel"))
        .values(in_stock=False, min_price_santim=None)
    )  # fmt: skip
    db.commit()
    assert shelf.found(sort="newest") == ["nokia", "tecno", "samsung", "itel"]


# -- the number on the cart ----------------------------------------------------------


def test_the_number_of_items_in_a_visitors_cart(shelf: Shelf, db: DbSession) -> None:
    visitor = ApiClient()
    empty = visitor.get("/cart/count")
    assert empty.json() == {"items": 0}
    assert empty.headers["cache-control"] == "no-store"  # it is one visitor's own
    assert db.scalar(select(func.count()).select_from(Cart)) == 0  # reading creates nothing
    assert visitor.http.cookies.get("markx_cart") is None
    add_to_cart(visitor, shelf.bazaar.a128["id"], 2)
    add_to_cart(visitor, shelf.offers["nokia"]["id"], 3)
    # Items, not lines: two of one phone and three of another are five.
    assert visitor.get("/cart/count").json() == {"items": 5}
    # Another visitor, and a made-up cookie, see nothing of it.
    assert ApiClient().get("/cart/count").json() == {"items": 0}
    forged = ApiClient()
    forged.http.cookies.set("markx_cart", "x" * 43)
    assert forged.get("/cart/count").json() == {"items": 0}
    visitor.delete("/cart")
    assert visitor.get("/cart/count").json() == {"items": 0}


def test_the_number_after_signing_in_is_the_carts_own_and_reading_it_moves_nothing(
    shelf: Shelf, db: DbSession
) -> None:
    """A visitor's cart moves into their own when the cart is opened. The
    number says what it will hold then, and changes nothing itself: the page
    that asks for it cannot give the browser its new cookies."""
    phone = "0911555061"
    before = ApiClient()
    before.sign_in(phone)
    add_to_cart(before, shelf.bazaar.a128["id"], 1)
    add_to_cart(before, shelf.offers["tecno"]["id"], 1)

    visitor = ApiClient()
    add_to_cart(visitor, shelf.bazaar.a128["id"], 3)
    add_to_cart(visitor, shelf.offers["nokia"]["id"], 2)
    visitor.sign_in(phone)
    token = visitor.http.cookies.get("markx_cart")
    assert token is not None
    lines = select(func.count()).select_from(CartItem)
    assert db.scalar(lines) == 4
    asked = visitor.get("/cart/count")
    # The larger quantity of the phone in both (3), the Tecno (1), the Nokia (2).
    assert asked.json() == {"items": 6}
    assert "set-cookie" not in asked.headers
    db.rollback()
    assert db.scalar(lines) == 4  # nothing moved
    assert visitor.http.cookies.get("markx_cart") == token

    cart = visitor.get("/cart").json()  # opening the cart moves it
    assert sum(item["quantity"] for g in cart["groups"] for item in g["items"]) == 6
    assert visitor.get("/cart/count").json() == {"items": 6}


def test_the_number_never_counts_more_lines_than_a_cart_holds(
    shelf: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What does not fit when a visitor's cart moves in is not counted before."""
    phone = "0911555062"
    before = ApiClient()
    before.sign_in(phone)
    add_to_cart(before, shelf.bazaar.a128["id"], 1)
    visitor = ApiClient()
    add_to_cart(visitor, shelf.offers["tecno"]["id"], 1)
    add_to_cart(visitor, shelf.offers["nokia"]["id"], 1)
    monkeypatch.setattr(orders, "MAX_CART_LINES", 2)
    visitor.sign_in(phone)
    assert visitor.get("/cart/count").json() == {"items": 2}
    cart = visitor.get("/cart").json()
    assert sum(item["quantity"] for g in cart["groups"] for item in g["items"]) == 2


def test_add_to_cart_once_more_lowers_nothing(shelf: Shelf) -> None:
    """The product page's "Add to cart" for something the cart already holds:
    the larger quantity stays, as when two carts meet. In the cart itself the
    number is exactly the one the buyer chooses."""
    visitor = ApiClient()
    offer = shelf.bazaar.a128["id"]

    def put(**body: Any) -> int:
        response = visitor.put(f"/cart/items/{offer}", json=body)
        assert response.status_code == 200, response.text
        [group] = response.json()["groups"]
        [item] = group["items"]
        return int(item["quantity"])

    assert put(quantity=1, keep_larger=True) == 1
    assert put(quantity=1, keep_larger=True) == 1  # pressed twice: not doubled
    assert put(quantity=4) == 4
    assert put(quantity=1, keep_larger=True) == 4
    assert put(quantity=5, keep_larger=True) == 5
    assert put(quantity=2) == 2
    assert visitor.get("/cart/count").json() == {"items": 2}


def test_staff_have_no_cart_and_no_number(shelf: Shelf, db: DbSession) -> None:
    """Staff powers and shopping never mix in one session (C.1): the cart is
    refused to them, and the header simply shows no number, also when the same
    person has a cart as a buyer."""
    phone = "0911000299"
    staff = staff_client(db, phone, StaffRole.SUPPORT)
    buyer = ApiClient()
    buyer.sign_in(phone)
    add_to_cart(buyer, shelf.bazaar.a128["id"], 2)
    assert buyer.get("/cart/count").json() == {"items": 2}
    assert error_code(staff.get("/cart")) == "customer_session_required"
    assert staff.get("/cart/count").json() == {"items": 0}


# -- the shop behind a review and a photo ---------------------------------------------


def test_a_products_reviews_name_the_shops_they_are_about(db: DbSession) -> None:
    """Also a shop that has stopped selling it, whose offer the page no longer
    shows; and one that has stopped trading, which has no page to open."""
    bazaar = Bazaar(db)
    slug = bazaar.product["slug"]
    page = ApiClient()
    # The name over its door, not the one on its licence.
    db.execute(update(Store).where(Store.slug == "alpha").values(name="Alpha Phones"))
    db.commit()

    def stores() -> list[dict[str, Any]]:
        found = page.get(f"/catalog/products/{slug}/reviews", params={"lang": "en"}).json()
        assert {review["store_slug"] for review in found["reviews"]} == {
            store["slug"] for store in found["stores"]
        }
        return list(found["stores"])

    assert stores() == []  # nobody has reviewed it
    bought = Bought(bazaar, [(bazaar.a128, 1), (bazaar.b128, 1)])
    for item in bought.items():
        assert bought.review(item, body="Works well.").status_code == 201
    alpha = {"slug": "alpha", "name": "Alpha Phones", "has_page": True}
    beta = {"slug": "beta", "name": "Beta", "has_page": True}
    assert stores() == [alpha, beta]

    # Beta sells it no longer: still named, and its page still opens.
    db.rollback()
    beta_id = uuid.UUID(bazaar.b_id)
    db.execute(update(Offer).where(Offer.seller_id == beta_id).values(status="paused"))
    db.commit()
    assert stores() == [alpha, beta]
    assert page.get("/catalog/stores/beta").status_code == 200

    # Suspended: its buyers' reviews stay, and it has no page.
    db.execute(update(Seller).where(Seller.id == beta_id).values(status="suspended"))
    db.commit()
    assert stores() == [alpha, {**beta, "has_page": False}]
    assert page.get("/catalog/stores/beta").status_code == 404
    # Closed for good: the same.
    db.execute(update(Seller).where(Seller.id == beta_id).values(status="closed"))
    db.commit()
    assert stores() == [alpha, {**beta, "has_page": False}]
    assert page.get("/catalog/stores/beta").status_code == 404

    # Its one review is hidden by staff: nothing on the page is about it.
    hidden = next(r for r in bought.buyer.get("/me/reviews").json() if r["store_slug"] == "beta")
    done = bazaar.staff.post(
        f"/admin/reviews/{hidden['id']}/moderate", json={"action": "hide", "reason": "Not about it"}
    )
    assert done.status_code == 200, done.text
    assert stores() == [alpha]


def test_a_products_pictures_name_the_shops_that_took_them(db: DbSession) -> None:
    bazaar = Bazaar(db)
    page = ApiClient()

    def pictures() -> dict[str, Any]:
        return dict(page.get(f"/catalog/products/{bazaar.product['slug']}/images").json())

    assert (pictures()["real_photos"], pictures()["stores"]) == ([], [])
    own = f"/seller/{bazaar.a_id}/products/{bazaar.product['id']}/photos"
    for _ in range(2):
        assert _upload(bazaar.a, own, phone_jpeg()).status_code == 202
    _render()
    shown = pictures()
    assert [photo["store_slug"] for photo in shown["real_photos"]] == ["alpha", "alpha"]
    assert shown["stores"] == [{"slug": "alpha", "name": "Alpha", "has_page": True}]
    # Taken away: neither the photos nor the name.
    for photo in shown["real_photos"]:
        gone = bazaar.a.post(f"/seller/{bazaar.a_id}/photos/{photo['id']}/withdraw")
        assert gone.status_code == 200, gone.text
    assert (pictures()["real_photos"], pictures()["stores"]) == ([], [])
