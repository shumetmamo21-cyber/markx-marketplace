"""One product in several sizes and colours (D-209), through the real API.

* A shop says once that its product comes in sizes, colours, both, or a word of its own; each has its
  own pieces, and a single one may have a price of its own.
* A buyer sees one card, one line and one page; the cart, the order and every message say which size.
* One product stays one product: one line in the shop's lists and in its price list, one press that
  confirms its prices, one of the goods of the first goal. It stays on sale while one size is there.
* A product that is there can get sizes later and lose one again: its link, photos, reviews and open
  orders stay, and a cart from before asks for the size.
* Two buyers want the last pair: one gets it.

Every test here fails on the code before D-209: a shop's own product had one version.
"""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from markx.admin.goals import first_goal
from markx.catalog.models import Product, ProductVariant
from markx.offers import price_list
from markx.offers.models import Inventory, Offer
from markx.sellers.models import Seller
from markx.telegram_bot import products as names
from markx.worker.runner import run_once
from tests.bazaar import Bazaar, assert_stock_is_consistent, stock
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, checkout, create_listing, listing_body, make_listing

SIZE = {"kind": "size"}
COLOUR = {"kind": "colour"}


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def shoes(bazaar: Bazaar, **more: Any) -> dict[str, Any]:
    """A pair of shoes in 40, 41 and 42: two, one and none."""
    return make_listing(
        bazaar.a, bazaar.a_id, _category(bazaar), handmade=False,
        **{
            "title_en": "Walking shoes",
            "differs_in": [SIZE],
            "choices": [
                {"words": ["40"], "quantity": 2},
                {"words": ["41"], "quantity": 1},
                {"words": ["42"], "quantity": 0},
            ],
            **more,
        },
    )  # fmt: skip


def _category(bazaar: Bazaar) -> str:
    return str(bazaar.product["category"]["id"])


def _ids(listing: dict[str, Any]) -> dict[str, str]:
    return {" ".join(one["words"]): one["offer_id"] for one in listing["choices"]}


def _put(bazaar: Bazaar, listing: dict[str, Any], **body: Any) -> Any:
    return bazaar.a.put(f"/seller/{bazaar.a_id}/listings/{listing['product_id']}/choices?lang=en", json=body)  # fmt: skip


def _listing(bazaar: Bazaar, listing: dict[str, Any]) -> dict[str, Any]:
    got = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{listing['product_id']}?lang=en")
    assert got.status_code == 200, got.text
    return dict(got.json())


def _offers(bazaar: Bazaar) -> list[dict[str, Any]]:
    rows = bazaar.a.get(f"/seller/{bazaar.a_id}/offers?lang=en").json()
    return [row for row in rows if row["is_own_listing"]]


def test_one_question_makes_one_product_in_sizes(bazaar: Bazaar, db: DbSession) -> None:
    made = shoes(bazaar)
    assert made["differs_in"] == [{"kind": "size", "name": "Size"}]
    assert [(one["label"], one["on_hand"]) for one in made["choices"]] == [
        ("Size 40", 2), ("Size 41", 1), ("Size 42", 0),
    ]  # fmt: skip
    assert (made["choice_count"], made["available"], made["on_hand"]) == (3, 3, 3)

    page = ApiClient().get(f"/catalog/products/{made['slug']}?lang=am").json()
    assert page["differs_in"] == ["መጠን"]
    assert [(v["words"], v["label"], v["is_active"]) for v in page["variants"]] == [
        (["40"], "ቁጥር 40", True), (["41"], "ቁጥር 41", True), (["42"], "ቁጥር 42", True),
    ]  # fmt: skip
    offers = ApiClient().get(f"/catalog/products/{made['slug']}/offers").json()
    assert offers["offer_count"] == 1
    there = {one["variant_id"]: one["in_stock"] for one in offers["offers"]}
    assert [there[v["id"]] for v in page["variants"]] == [True, True, False]

    (row,) = _offers(bazaar)
    assert (row["on_hand"], row["available"], row["variant_label"]) == (3, 3, "")
    assert [one["available"] for one in row["choices"]] == [2, 1, 0]
    assert [one["choice_count"] for one in bazaar.a.get(f"/seller/{bazaar.a_id}/listings").json()] == [3]  # fmt: skip
    assert_stock_is_consistent(db)


def test_size_and_colour_together_and_a_word_of_the_shops_own(bazaar: Bazaar) -> None:
    dress = shoes(
        bazaar, title_en="Dress", differs_in=[SIZE, COLOUR],
        choices=[
            {"words": ["S", "ጥቁር"], "quantity": 1},
            {"words": ["S", "Mint"], "quantity": 1},
            {"words": ["XL", "black"], "quantity": 2, "price_santim": 300_000},
        ],
    )  # fmt: skip
    # A common colour is one colour, whichever way the shop wrote it.
    assert [one["label"] for one in dress["choices"]] == ["Size S · Black", "Size S · Mint", "Size XL · Black"]  # fmt: skip
    assert [one["own_price"] for one in dress["choices"]] == [False, False, True]
    amharic = ApiClient().get(f"/catalog/products/{dress['slug']}?lang=am").json()
    assert [v["label"] for v in amharic["variants"]] == ["መጠን S · ጥቁር", "መጠን S · Mint", "መጠን XL · ጥቁር"]  # fmt: skip
    assert [v["colour"] for v in amharic["variants"]] == ["black", "Mint", "black"]
    oil = shoes(
        bazaar, title_en="Cooking oil", differs_in=[{"kind": "own", "name": "Litres"}],
        choices=[{"words": ["1"], "quantity": 4}, {"words": ["5"], "quantity": 2}],
    )  # fmt: skip
    assert [one["label"] for one in oil["choices"]] == ["Litres: 1", "Litres: 5"]


@pytest.mark.parametrize(
    ("wrong", "code"),
    [
        ({"differs_in": []}, "choices_invalid"),
        ({"differs_in": [SIZE, SIZE]}, "choices_invalid"),
        ({"differs_in": [{"kind": "own"}]}, "choices_word_missing"),
        ({"choices": []}, "choices_missing"),
        ({"choices": [{"words": ["41", "red"], "quantity": 1}]}, "choice_word_invalid"),
        ({"choices": [{"words": ["xl"], "quantity": 1}, {"words": ["XL"], "quantity": 1}]}, "choice_twice"),
        ({"choices": [{"words": ["41"], "quantity": 0}]}, "stock_or_made_to_order"),
        ({"choices": [{"words": ["41"], "quantity": 2}, {"words": ["42"]}]}, "choice_count_missing"),
        ({"digital_delivery": "key", "delivers_by_seller_rider": False, "offers_shop_collection": False}, "choices_not_digital"),
    ],
)  # fmt: skip
def test_what_cannot_be_read_as_sizes_is_refused_and_nothing_is_made(
    bazaar: Bazaar, db: DbSession, wrong: dict[str, Any], code: str
) -> None:
    body = listing_body(_category(bazaar), differs_in=[SIZE], choices=[{"words": ["41"], "quantity": 1}]) | wrong  # fmt: skip
    answer = create_listing(bazaar.a, bazaar.a_id, body)
    assert (answer.status_code, error_code(answer)) == (422, code)
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Product).where(Product.owner_seller_id.is_not(None))) == 0  # fmt: skip


def test_the_cart_the_order_and_every_message_say_which_size(bazaar: Bazaar, db: DbSession) -> None:
    made = shoes(bazaar)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, _ids(made)["41"])
    (group,) = buyer.get("/cart?lang=en").json()["groups"]
    assert group["items"][0]["variant_label"] == "Size 41"
    placed = checkout(buyer, address, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    (part,) = placed.json()["seller_orders"]
    assert [item["variant_label"] for item in part["items"]] in (["Size 41"], ["ቁጥር 41"])
    shop = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part['id']}?lang=en").json()
    assert shop["items"][0]["variant_label"] == "Size 41"
    its = uuid.UUID(part["id"])
    assert names.for_seller_orders(db, [its], "en")[its] == "Walking shoes (Size 41)"
    assert names.for_seller_orders(db, [its], "am")[its] == "Walking shoes (ቁጥር 41)"
    # One pair was there, and it is held: the others are on sale as before.
    assert stock(db, _ids(made)["41"]) == (1, 1)
    assert stock(db, _ids(made)["40"]) == (2, 0)
    (row,) = _offers(bazaar)
    assert (row["on_hand"], row["reserved"], row["available"]) == (3, 1, 2)
    assert_stock_is_consistent(db)


def test_two_buyers_want_the_last_pair_and_one_gets_it(bazaar: Bazaar, db: DbSession) -> None:
    last = _ids(shoes(bazaar))["41"]
    buyers = [bazaar.buyer() for _ in range(6)]
    for client, _ in buyers:
        add_to_cart(client, last)

    def order(one: tuple[ApiClient, str]) -> Any:
        return checkout(one[0], one[1], {"alpha": "seller_rider"})

    with ThreadPoolExecutor(len(buyers)) as together:
        answers = list(together.map(order, buyers))
    assert sorted(one.status_code for one in answers) == [201, *[409] * 5]
    assert stock(db, last) == (1, 1)
    assert_stock_is_consistent(db)


def test_one_press_is_for_all_sizes(bazaar: Bazaar, db: DbSession) -> None:
    made = shoes(bazaar, choices=[
        {"words": ["40"], "quantity": 2},
        {"words": ["41"], "quantity": 1},
        {"words": ["42"], "quantity": 1, "price_santim": 280_000},
    ])  # fmt: skip
    (row,) = _offers(bazaar)
    path = f"/seller/{bazaar.a_id}/offers/{row['id']}"

    def prices() -> list[int]:
        return [one["price_santim"] for one in _listing(bazaar, made)["choices"]]

    assert bazaar.a.patch(path, json={"price_santim": 260_000}).status_code == 200
    assert prices() == [260_000, 260_000, 280_000], "one with a price of its own keeps it"
    live = f"/catalog/products/{made['slug']}/offers"
    bazaar.a.post(f"{path}/pause")
    assert ApiClient().get(live).json()["offers"] == []
    assert _offers(bazaar)[0]["status"] == "paused"
    bazaar.a.post(f"{path}/resume")
    assert len(ApiClient().get(live).json()["offers"]) == 3
    everything = bazaar.a.post(f"/seller/{bazaar.a_id}/offers/check-in", json={}).json()
    assert everything == {"confirmed": 3}, "two of the catalogue, and the shoes once"
    assert bazaar.a.post(
        f"/seller/{bazaar.a_id}/offers/check-in", json={"offer_ids": [row["id"]]}
    ).json() == {"confirmed": 1}
    db.rollback()
    stamps = set(db.scalars(
        select(Offer.price_confirmed_at).join(ProductVariant, ProductVariant.id == Offer.variant_id)
        .where(ProductVariant.product_id == uuid.UUID(made["product_id"]))
    ))  # fmt: skip
    assert len(stamps) == 1
    figures = bazaar.a.get(f"/seller/{bazaar.a_id}/dashboard").json()
    assert figures["active_offers"] == 3
    # Staff take down the product and not one size of it.
    down = bazaar.staff.post(f"/admin/offers/{row['id']}/remove", json={"reason": "a test"})
    assert down.status_code == 200, down.text
    assert ApiClient().get(live).json().get("offers", []) == []
    assert error_code(_put(bazaar, made, differs_in=[SIZE], choices=[{"words": ["44"], "quantity": 1}])) in (
        "listing_not_editable", "offer_removed_by_staff",
    )  # fmt: skip


def test_one_of_the_goods_of_the_first_goal_and_one_line_in_the_price_list(
    bazaar: Bazaar, db: DbSession
) -> None:
    before = first_goal(db).products.have
    made = shoes(bazaar, choices=[
        {"words": ["40"], "quantity": 2, "price_santim": 240_000},
        {"words": ["41"], "quantity": 1},
        {"words": ["42"], "quantity": 0, "price_santim": 100_000},
    ])  # fmt: skip
    db.rollback()
    assert first_goal(db).products.have == before + 1
    seller = db.get_one(Seller, uuid.UUID(bazaar.a_id))
    text = price_list.make(db, seller, "en").text
    assert text is not None
    (line,) = [one for one in text.splitlines() if "Walking shoes" in one]
    assert line.replace("\N{NO-BREAK SPACE}", " ") == "• Walking shoes (40, 41) – from ETB 2,400"
    (shop,) = [
        one for one in ApiClient().get("/catalog/stores/alpha/offers?lang=en").json()
        if one["product_slug"] == made["slug"]
    ]  # fmt: skip
    assert (shop["price_santim"], shop["prices_differ"], shop["comes_in"], shop["in_stock"]) == (
        240_000, True, "40, 41", True,
    )  # fmt: skip


def test_it_is_found_by_its_size_and_goes_when_the_last_one_is_sold(
    bazaar: Bazaar, db: DbSession
) -> None:
    made = shoes(bazaar)
    plain = make_listing(
        bazaar.a, bazaar.a_id, _category(bazaar), title_en="Other shoes", handmade=False
    )
    _work()

    def found(words: str) -> list[str]:
        answer = ApiClient().get("/search", params={"q": words, "lang": "en"}).json()
        return [one["slug"] for one in answer["results"]]

    assert found("shoes 41")[0] == made["slug"]
    assert found("ጫማ 41")[0] == made["slug"]
    assert found("ጫማ ቁጥር 41")[0] == made["slug"]
    assert found("shoes size 41")[0] == made["slug"]
    assert set(found("shoes 42")) == {made["slug"], plain["slug"]}
    card = ApiClient().get("/search", params={"q": "shoes 41", "lang": "en"}).json()["results"][0]
    assert (card["offer_count"], card["in_stock"]) == (1, True)
    count = _ids(made)
    bazaar.a.put(
        f"/seller/{bazaar.a_id}/listings/{made['product_id']}/counts",
        json={"counts": [{"offer_id": count["40"], "on_hand": 0}]},
    )
    _work()
    card = next(
        one for one in ApiClient().get("/search", params={"q": "shoes"}).json()["results"]
        if one["slug"] == made["slug"]
    )  # fmt: skip
    assert card["in_stock"], "one size is left, so it stays on sale"


def _work() -> None:
    run_once(datetime.now(UTC), jobs=())


def test_all_counts_are_kept_or_none(bazaar: Bazaar, db: DbSession) -> None:
    made = shoes(bazaar)
    its = _ids(made)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, its["41"])
    assert checkout(buyer, address, {"alpha": "seller_rider"}).status_code == 201  # fmt: skip
    path = f"/seller/{bazaar.a_id}/listings/{made['product_id']}/counts"
    refused = bazaar.a.put(path, json={"counts": [
        {"offer_id": its["40"], "on_hand": 9}, {"offer_id": its["41"], "on_hand": 0},
    ]})  # fmt: skip
    assert (refused.status_code, error_code(refused)) == (409, "stock_below_reserved")
    assert refused.json()["error"]["details"]["offer_id"] == its["41"]
    assert stock(db, its["40"]) == (2, 0)
    done = bazaar.a.put(path, json={"counts": [
        {"offer_id": its["40"], "on_hand": 9}, {"offer_id": its["42"], "on_hand": 4},
    ]})  # fmt: skip
    assert [one["on_hand"] for one in done.json()["choices"]] == [9, 1, 4]
    strange = bazaar.a.put(path, json={"counts": [{"offer_id": bazaar.a128["id"], "on_hand": 1}]})
    assert error_code(strange) == "offer_not_found"
    other = bazaar.b.put(
        f"/seller/{bazaar.b_id}/listings/{made['product_id']}/counts",
        json={"counts": [{"offer_id": its["40"], "on_hand": 1}]},
    )
    assert other.status_code == 404
    assert_stock_is_consistent(db)


def test_a_product_gets_sizes_later_and_loses_one_again(bazaar: Bazaar, db: DbSession) -> None:
    plain = make_listing(
        bazaar.a, bazaar.a_id, _category(bazaar), title_en="Walking shoes", handmade=False, quantity=5
    )  # fmt: skip
    buyer, address = bazaar.buyer()
    waiting, _ = bazaar.buyer()
    add_to_cart(buyer, plain["offer_id"], 2)
    placed = checkout(buyer, address, {"alpha": "seller_rider"}).json()
    add_to_cart(waiting, plain["offer_id"])

    sized = _put(bazaar, plain, differs_in=[SIZE], choices=[
        {"words": ["40"], "quantity": 1}, {"words": ["41"], "quantity": 2},
    ])  # fmt: skip
    assert sized.status_code == 200, sized.text
    now = sized.json()
    assert (now["slug"], len(now["photos"]), now["price_santim"]) == (plain["slug"], 1, 250_000)
    assert [one["on_hand"] for one in now["choices"]] == [1, 2]
    assert stock(db, plain["offer_id"]) == (2, 2), "what the order holds stays held"
    (row,) = _offers(bazaar)
    assert row["on_hand"] == 3

    # A cart from before asks for the size, and choosing one takes its place.
    (group,) = waiting.get("/cart?lang=en").json()["groups"]
    assert [one["problem"] for one in group["items"]] == ["choice_needed"]
    add_to_cart(waiting, _ids(now)["41"])
    (group,) = waiting.get("/cart?lang=en").json()["groups"]
    assert [(one["variant_label"], one["problem"]) for one in group["items"]] == [("Size 41", None)]

    # The open order goes on; called off, its two pairs are in the shop and the shop reads it.
    assert now["came_back"] == []
    gone = buyer.post(f"/me/orders/{placed['id']}/seller-orders/{placed['seller_orders'][0]['id']}/cancel", json={})  # fmt: skip
    assert gone.status_code == 200, gone.text
    assert _listing(bazaar, plain)["came_back"] == [{"label": "", "pieces": 2}]

    # One size goes again, another one comes, and 41 keeps its count although none was sent.
    later = _put(bazaar, plain, differs_in=[SIZE], choices=[
        {"words": ["41"]}, {"words": ["43"], "quantity": 2},
    ])  # fmt: skip
    assert later.status_code == 200, later.text
    assert [(one["label"], one["on_hand"]) for one in later.json()["choices"]] == [
        ("Size 41", 2), ("Size 43", 2),
    ]  # fmt: skip
    assert ApiClient().get(f"/catalog/products/{plain['slug']}").status_code == 200
    # And it can be one version again.
    back = _put(bazaar, plain, quantity=7)
    assert (back.json()["choices"], back.json()["on_hand"]) == ([], 7)
    assert _ids(back.json()) == {}
    assert_stock_is_consistent(db)


def test_a_photo_belongs_to_a_colour(bazaar: Bazaar) -> None:
    body = listing_body(
        _category(bazaar), differs_in=[COLOUR], photo_colours=["ቀይ", None],
        choices=[{"words": ["red"], "quantity": 1}, {"words": ["blue"], "quantity": 1}],
    )  # fmt: skip
    made = create_listing(bazaar.a, bazaar.a_id, body, photos=2).json()
    first, second = made["photos"]
    assert (first["colour"], first["colour_label"], second["colour"]) == ("red", "Red", None)
    path = f"/seller/{bazaar.a_id}/listings/{made['product_id']}/photos/{second['id']}/colour"
    assert bazaar.a.put(path, json={"colour": "Blue"}).json()["photos"][1]["colour"] == "blue"
    assert bazaar.a.put(path, json={"colour": None}).json()["photos"][1]["colour"] is None
    assert bazaar.b.put(path, json={"colour": "Blue"}).status_code in (403, 404)


def test_every_offer_has_its_stock_row(bazaar: Bazaar, db: DbSession) -> None:
    made = shoes(bazaar)
    db.rollback()
    of_it = select(Offer.id).join(ProductVariant, ProductVariant.id == Offer.variant_id).where(
        ProductVariant.product_id == uuid.UUID(made["product_id"])
    )  # fmt: skip
    assert db.scalar(select(func.count()).select_from(Inventory).where(Inventory.offer_id.in_(of_it))) == 3  # fmt: skip


def test_red_shoes_in_a_cart_and_an_order_are_red(bazaar: Bazaar) -> None:
    """The photo beside what somebody chose shows its colour; without such a photo, the first one."""
    made = make_listing(
        bazaar.a, bazaar.a_id, _category(bazaar), photos=3, differs_in=[COLOUR],
        photo_colours=[None, "Black", "Red"],
        choices=[{"words": [word], "quantity": 2} for word in ("Black", "Red", "Green")],
    )  # fmt: skip
    page = ApiClient().get(f"/catalog/products/{made['slug']}/images").json()
    first, black, red = (one["thumb_url"] for one in page["catalogue"])
    buyer = ApiClient()
    for offer, seen in zip(made["choices"], (black, red, first), strict=True):
        add_to_cart(buyer, offer["offer_id"])
        (group,) = buyer.get("/cart").json()["groups"]
        assert [one["thumb_url"] for one in group["items"] if one["offer_id"] == offer["offer_id"]] == [seen]  # fmt: skip
