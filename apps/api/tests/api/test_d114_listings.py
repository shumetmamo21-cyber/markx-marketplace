"""A shop lists anything legal from its phone (D-114), through the real API.

The founder's rules (3 December 2026, part 2), each proven here:

* a shop lists an item in a few steps: a title, a category, the condition,
  a description, a price, a stock count or "made to order" with the days
  needed, at least one photo, and the ways the buyer can receive it.
  English is enough;
* buyers see the shop's own photos, find the listing in search and in its
  category, and order it like any offer, with the same rules: the
  not-your-own-shop rule included;
* the shop confirms the list of things never sold, and an obviously banned
  listing is refused, when it is made and when its words change;
* a listing goes live at once (PROVISIONAL P-114-4); staff see every
  listing with its open reports, and take one down as before;
* another shop can neither see, change nor sell on a shop's listing;
* the broad category tree and the banned words are added beside what
  exists: the phone categories and their products stay as they were, and
  staff edit both lists as before.

Every test here fails on the code before D-114: the listing routes, the
listing columns, the starting lists and the staff list do not exist there.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Iterator
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session as DbSession

from markx.audit.models import AuditLog
from markx.catalog.models import Product, ProductImage
from markx.core import settings_store
from markx.core.ethiopic import normalize_text
from markx.worker.runner import run_once
from tests.bazaar import Bazaar, stock
from tests.conftest import API_DIR, ApiClient, error_code
from tests.factories import (
    add_to_cart,
    address_body,
    checkout,
    create_listing,
    image_bytes,
    listing_body,
    make_listing,
    make_seller,
    render_product_pictures,
)

MIGRATION = (
    API_DIR / "migrations" / "versions" / "20261203_0900_seller_listings_and_made_to_order.py"
)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("markx_migration_0026", MIGRATION)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _seed(migrator_engine: Engine) -> tuple[int, int]:
    """The migration's starting lists, added exactly as `alembic upgrade`
    adds them (each test starts from empty tables)."""
    with migrator_engine.begin() as connection:
        added: tuple[int, int] = _migration().seed_starter_lists(connection)
    return added


def _walk(nodes: list[dict[str, Any]]) -> Iterator[dict[str, Any]]:
    for node in nodes:
        yield node
        yield from _walk(node["children"])


def _categories(client: ApiClient, path: str = "/catalog/categories") -> dict[str, dict[str, Any]]:
    return {node["slug"]: node for node in _walk(client.get(path).json())}


def _refresh() -> None:
    """The worker's next pass: the search documents are rebuilt."""
    run_once(datetime.now(UTC), jobs=())


def _slugs(response: Any) -> list[str]:
    assert response.status_code == 200, response.text
    return [card["slug"] for card in response.json()["results"]]


def _detail(client: ApiClient, seller_id: str, product_id: str) -> dict[str, Any]:
    response = client.get(f"/seller/{seller_id}/listings/{product_id}", params={"lang": "en"})
    assert response.status_code == 200, response.text
    return dict(response.json())


# -- listing from a phone, found and ordered like any offer ----------------------------------


def test_a_shop_lists_a_used_item_and_buyers_find_it_and_order_it_like_any_offer(
    bazaar: Bazaar, db: DbSession, migrator_engine: Engine
) -> None:
    _seed(migrator_engine)
    crafts = _categories(bazaar.staff, "/admin/catalog/categories")["handmade-and-crafts"]
    body = listing_body(
        crafts["id"], title_en="Hand-carved olive wood bowl", condition="used", quantity=2,
        description_en="Carved by hand, used twice.\nAbout 20 cm across.",
    )  # fmt: skip
    created = create_listing(bazaar.a, bazaar.a_id, body, photos=2)
    assert created.status_code == 201, created.text
    listing = created.json()
    product_id, offer_id, slug = listing["product_id"], listing["offer_id"], listing["slug"]
    # Live at once (P-114-4), in the shop's own words; English is enough.
    assert {
        k: listing[k]
        for k in ("status", "offer_status", "title", "title_am", "condition", "handmade",
                  "price_santim", "available", "on_hand", "made_to_order_days", "category_id",
                  "removed_by_staff")
    } == {
        "status": "approved", "offer_status": "active", "title": "Hand-carved olive wood bowl",
        "title_am": "Hand-carved olive wood bowl", "condition": "used", "handmade": True,
        "price_santim": 250_000, "available": 2, "on_hand": 2, "made_to_order_days": None,
        "category_id": crafts["id"], "removed_by_staff": False,
    }  # fmt: skip
    # Its photos are the shop's own; a buyer sees the listing once one is
    # ready, never before (D-113).
    assert [p["status"] for p in listing["photos"]] == ["processing", "processing"]
    assert listing["shown_to_buyers"] is False
    visitor = ApiClient()
    assert visitor.get(f"/catalog/products/{slug}").status_code == 404

    render_product_pictures(product_id)
    _refresh()
    detail = _detail(bazaar.a, bazaar.a_id, product_id)
    assert detail["shown_to_buyers"] is True
    assert [p["status"] for p in detail["photos"]] == ["ready", "ready"]
    page = visitor.get(f"/catalog/products/{slug}")
    assert page.status_code == 200, page.text
    assert page.json()["sold_by"] == {"store_slug": "alpha", "store_name": "Alpha"}
    assert (page.json()["name"], page.json()["handmade"]) == ("Hand-carved olive wood bowl", True)
    pictures = visitor.get(f"/catalog/products/{slug}/images").json()["catalogue"]
    assert [p["id"] for p in pictures] == [p["id"] for p in detail["photos"]]
    # A shared catalogue product is sold by every shop, not one.
    assert visitor.get(f"/catalog/products/{bazaar.product['slug']}").json()["sold_by"] is None

    (offer,) = visitor.get(f"/catalog/products/{slug}/offers").json()["offers"]
    assert (offer["id"], offer["store_slug"], offer["in_stock"], offer["made_to_order_days"]) == (
        offer_id, "alpha", True, None,
    )  # fmt: skip
    (card,) = [
        c
        for c in visitor.get("/search", params={"q": "olive wood bowl"}).json()["results"]
        if c["slug"] == slug
    ]
    assert (card["in_stock"], card["min_price_santim"]) == (True, 250_000)
    assert card["thumb_url"] == pictures[0]["thumb_url"]
    assert slug in _slugs(visitor.get("/search", params={"category": "handmade-and-crafts"}))
    (row,) = bazaar.a.get(f"/seller/{bazaar.a_id}/listings", params={"lang": "en"}).json()
    assert (row["product_id"], row["shown_to_buyers"]) == (product_id, True)

    # Ordered exactly like any offer: the stock is held as before.
    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, offer_id, 2)
    placed = checkout(buyer, address_id, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    assert stock(db, offer_id) == (2, 2)
    (item,) = placed.json()["seller_orders"][0]["items"]
    assert (item["made_to_order_days"], item["buyer_note"]) == (None, None)

    # The not-your-own-shop rule: the shop's own people cannot order it.
    own = bazaar.a.post(
        "/me/addresses", json=address_body(bazaar.area_id, recipient_name="Abebe")
    ).json()
    add_to_cart(bazaar.a, offer_id, 1)
    refused = checkout(bazaar.a, own["id"], {"alpha": "shop_collection"})
    assert refused.status_code == 403
    assert error_code(refused) == "own_store"

    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "listing.create", AuditLog.target_id == product_id)
        )
        == 1
    )


def test_a_listing_is_cancelled_received_reviewed_and_limited_like_any_offer(
    bazaar: Bazaar, db: DbSession
) -> None:
    """An offer's order paths, unchanged for a listing: the buyer cancels
    before the shop answers and the stock is free again; a completed order is
    reviewed, and the review shows on the listing's own page; and the limit
    on units waiting for the shop's answer (D-099) holds for an item made to
    order too, although it holds no stock."""
    bowl = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], quantity=3)
    offer_id, slug = bowl["offer_id"], bowl["slug"]

    buyer, address_id = bazaar.buyer()
    add_to_cart(buyer, offer_id, 2)
    placed = checkout(buyer, address_id, {"alpha": "shop_collection"})
    assert placed.status_code == 201, placed.text
    assert stock(db, offer_id) == (3, 2)
    order_id, part_id = placed.json()["id"], placed.json()["seller_orders"][0]["id"]
    cancelled = buyer.post(f"/me/orders/{order_id}/seller-orders/{part_id}/cancel", json={})
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["seller_orders"][0]["status"] == "cancelled"
    assert stock(db, offer_id) == (3, 0)

    add_to_cart(buyer, offer_id, 1)
    placed = checkout(buyer, address_id, {"alpha": "shop_collection"})
    assert placed.status_code == 201, placed.text
    order_id, part_id = placed.json()["id"], placed.json()["seller_orders"][0]["id"]
    base = f"/seller/{bazaar.a_id}/orders/{part_id}"
    for step in ("confirm", "ready"):
        assert bazaar.a.post(f"{base}/{step}").status_code == 200
    (mine,) = buyer.get(f"/me/orders/{order_id}").json()["seller_orders"]
    handed = bazaar.a.post(f"{base}/handover", json={"code": mine["handover_code"]})
    assert handed.status_code == 200, handed.text
    received = buyer.post(f"/me/orders/{order_id}/seller-orders/{part_id}/confirm-received")
    assert received.status_code == 200, received.text
    assert stock(db, offer_id) == (2, 0)
    (item,) = mine["items"]
    review = buyer.post(
        f"/me/orders/{order_id}/items/{item['id']}/review",
        json={"product_rating": 5, "seller_rating": 5, "body": "Warm and well made."},
    )
    assert review.status_code == 201, review.text
    assert review.json()["status"] == "published"
    shown = ApiClient().get(f"/catalog/products/{slug}/reviews").json()["reviews"]
    assert [(r["body"], r["store_slug"]) for r in shown] == [("Warm and well made.", "alpha")]

    # 5 units of one offer may wait for the shop's answer where nobody has confirmed the
    # buyer's number (P-099-3, D-215): for an item made to order as for one in stock.
    wallet = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en="Custom leather wallet",
        quantity=0, made_to_order_days=7,
    )  # fmt: skip
    settings_store.set_setting(db, "risk.new_account_max_open_orders", 2)
    db.commit()
    other, other_address = bazaar.unproved_buyer(db)
    made = other.put(f"/cart/items/{wallet['offer_id']}", json={"quantity": 5, "note": "Black"})
    assert made.status_code == 200, made.text
    first = checkout(other, other_address, {"alpha": "shop_collection"})
    assert first.status_code == 201, first.text
    assert stock(db, wallet["offer_id"]) == (0, 0)
    more = other.put(f"/cart/items/{wallet['offer_id']}", json={"quantity": 1, "note": "Brown"})
    assert more.status_code == 200, more.text
    refused = checkout(other, other_address, {"alpha": "shop_collection"})
    assert refused.status_code == 409
    assert error_code(refused) == "unconfirmed_offer_limit"


def test_a_listing_needs_a_photo_the_banned_list_a_way_to_deliver_and_stock_or_made_to_order(
    bazaar: Bazaar, db: DbSession
) -> None:
    category = bazaar.catalog["electronics"]
    products_before = db.scalar(select(func.count()).select_from(Product))
    images_before = db.scalar(select(func.count()).select_from(ProductImage))

    def refused(body: dict[str, Any], *, photos: int = 1) -> tuple[int, str]:
        response = create_listing(bazaar.a, bazaar.a_id, body, photos=photos)
        return response.status_code, error_code(response)

    assert refused(listing_body(category), photos=0) == (422, "photo_required")
    # The shop confirms the list of things never sold on MarkX.
    assert refused(listing_body(category, accepts_banned_list=False)) == (
        422, "validation_failed",
    )  # fmt: skip
    no_confirmation = listing_body(category)
    del no_confirmation["accepts_banned_list"]
    assert refused(no_confirmation) == (422, "validation_failed")
    # A stock count, or made to order: one of the two.
    assert refused(listing_body(category, quantity=0)) == (422, "stock_or_made_to_order")
    assert refused(listing_body(category, quantity=0, made_to_order_days=91)) == (
        422, "validation_failed",
    )  # fmt: skip
    assert refused(listing_body(category, quantity=0, made_to_order_days=0)) == (
        422, "validation_failed",
    )  # fmt: skip
    assert refused(
        listing_body(category, delivers_by_seller_rider=False, offers_shop_collection=False)
    ) == (422, "delivery_option_required")
    assert refused(listing_body(category, title_en="  ")) == (422, "validation_failed")
    assert refused(listing_body(category, specs={"os": "Android"})) == (422, "validation_failed")
    # An offer's rules hold for a listing: a used item needs a shop at
    # verification level 2 (PROVISIONAL F-04).
    low, low_id = make_seller(
        bazaar.staff, "0911000003", tin="0000000003", trade_name="Gamma",
        contact_phone="0911000003", level=1,
    )  # fmt: skip
    used = create_listing(low, low_id, listing_body(category, condition="used"))
    assert (used.status_code, error_code(used)) == (403, "used_goods_need_level_two")
    # Nothing was made, and no photo kept, for any of them.
    db.rollback()
    assert db.scalar(select(func.count()).select_from(Product)) == products_before
    assert db.scalar(select(func.count()).select_from(ProductImage)) == images_before

    # Amharic is optional: the English words are shown in both languages.
    made = create_listing(bazaar.a, bazaar.a_id, listing_body(category))
    assert made.status_code == 201, made.text
    am = bazaar.a.get(
        f"/seller/{bazaar.a_id}/listings/{made.json()['product_id']}", params={"lang": "am"}
    ).json()
    assert (am["title"], am["title_am"], am["description_am"]) == (
        "Hand-woven cotton gabi", "Hand-woven cotton gabi", "A warm cotton gabi, woven by hand.",
    )  # fmt: skip


def test_an_obviously_banned_listing_is_refused_when_made_and_when_changed(
    bazaar: Bazaar, migrator_engine: Engine
) -> None:
    _seed(migrator_engine)
    category = bazaar.catalog["electronics"]

    def refused(**fields: Any) -> tuple[int, str, str]:
        response = create_listing(bazaar.a, bazaar.a_id, listing_body(category, **fields))
        return (
            response.status_code,
            error_code(response),
            response.json()["error"]["details"]["term"],
        )

    assert refused(title_en="Pistol, almost new") == (422, "restricted_goods", "pistol")
    assert refused(title_am="ሽጉጥ ለሽያጭ") == (422, "restricted_goods", "ሽጉጥ")
    assert refused(description_en="An AK-47 in its case.") == (422, "restricted_goods", "AK-47")
    assert refused(description_en="Office 2021, cracked software, lifetime.") == (
        422, "restricted_goods", "cracked software",
    )  # fmt: skip
    assert refused(title_en="STOLEN bicycle, cheap") == (422, "restricted_goods", "stolen")
    # Ordinary goods are not caught: a used phone with a cracked screen, an
    # ivory-coloured dress.
    for title in ("Used phone, cracked screen", "Ivory wedding dress"):
        made = create_listing(bazaar.a, bazaar.a_id, listing_body(category, title_en=title))
        assert made.status_code == 201, made.text

    # Changing the words is checked the same way.
    product_id = made.json()["product_id"]
    path = f"/seller/{bazaar.a_id}/listings/{product_id}"
    changed = bazaar.a.patch(path, json={"description_en": "Comes with ammunition."})
    assert changed.status_code == 422
    assert error_code(changed) == "restricted_goods"
    assert _detail(bazaar.a, bazaar.a_id, product_id)["description_en"] == (
        "A warm cotton gabi, woven by hand."
    )


# -- the shop changes, adds photos to and ends its own listing --------------------------


def test_a_shop_changes_its_listing_keeps_a_photo_always_and_ends_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    product_id, offer_id, slug = listing["product_id"], listing["offer_id"], listing["slug"]
    path = f"/seller/{bazaar.a_id}/listings/{product_id}"
    (first,) = _detail(bazaar.a, bazaar.a_id, product_id)["photos"]

    # Never the last photo: a buyer always sees one (D-113).
    last = bazaar.a.post(f"{path}/photos/{first['id']}/remove")
    assert last.status_code == 409
    assert error_code(last) == "last_photo"
    added = bazaar.a.post(f"{path}/photos", files={"file": ("p.png", image_bytes(), "image/png")})
    assert added.status_code == 202, added.text
    render_product_pictures(product_id)
    removed = bazaar.a.post(f"{path}/photos/{first['id']}/remove")
    assert removed.status_code == 200, removed.text
    assert [p["id"] for p in removed.json()["photos"]] == [added.json()["id"]]
    public = ApiClient().get(f"/catalog/products/{slug}/images").json()["catalogue"]
    assert [p["id"] for p in public] == [added.json()["id"]]

    # The words, the handmade mark and "made to order"; only what is sent changes.
    changed = bazaar.a.patch(
        path, json={"title_en": "Cotton gabi, extra large", "handmade": False,
                    "made_to_order_days": 5},
    )  # fmt: skip
    assert changed.status_code == 200, changed.text
    assert {k: changed.json()[k] for k in ("title_en", "description_en", "handmade",
                                           "made_to_order_days")} == {
        "title_en": "Cotton gabi, extra large", "description_en": "A warm cotton gabi, woven by hand.",
        "handmade": False, "made_to_order_days": 5,
    }  # fmt: skip
    back = bazaar.a.patch(path, json={"made_to_order_days": None})
    assert back.json()["made_to_order_days"] is None
    assert back.json()["title_en"] == "Cotton gabi, extra large"
    assert bazaar.a.patch(path, json={"made_to_order_days": 91}).status_code == 422

    # Ended: it leaves search and its page; the shop still sees it.
    _refresh()
    assert slug in _slugs(ApiClient().get("/search", params={"q": "cotton gabi"}))
    ended = bazaar.a.post(f"{path}/end")
    assert ended.status_code == 200, ended.text
    assert (ended.json()["status"], ended.json()["offer_status"]) == ("archived", "removed")
    _refresh()
    assert ApiClient().get(f"/catalog/products/{slug}").status_code == 404
    assert slug not in _slugs(ApiClient().get("/search", params={"q": "cotton gabi"}))
    buyer, _ = bazaar.buyer()
    assert buyer.put(f"/cart/items/{offer_id}", json={"quantity": 1}).status_code == 404
    again = bazaar.a.patch(path, json={"title_en": "Back again"})
    assert again.status_code == 409
    assert error_code(again) == "listing_not_editable"
    (row,) = bazaar.a.get(f"/seller/{bazaar.a_id}/listings").json()
    assert (row["status"], row["offer_status"], row["shown_to_buyers"]) == (
        "archived", "removed", False,
    )  # fmt: skip
    assert db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.action.in_(("listing.update", "listing.end", "listing.photo_remove")),
               AuditLog.target_id.in_((product_id, first["id"])))
    ) == 4  # fmt: skip


def test_another_shop_can_neither_see_change_nor_sell_on_a_listing(bazaar: Bazaar) -> None:
    listing = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    product_id = listing["product_id"]
    (photo,) = _detail(bazaar.a, bazaar.a_id, product_id)["photos"]
    mine = f"/seller/{bazaar.b_id}/listings/{product_id}"

    for response in (
        bazaar.b.get(mine),
        bazaar.b.patch(mine, json={"title_en": "Mine now"}),
        bazaar.b.post(f"{mine}/photos", files={"file": ("p.png", image_bytes(), "image/png")}),
        bazaar.b.post(f"{mine}/photos/{photo['id']}/remove"),
        bazaar.b.post(f"{mine}/end"),
    ):
        assert response.status_code == 404, response.text
        assert error_code(response) == "listing_not_found"
    # Not even through the other shop's own address.
    theirs = bazaar.b.get(f"/seller/{bazaar.a_id}/listings/{product_id}")
    assert (theirs.status_code, error_code(theirs)) == (404, "seller_not_found")
    # One offer only, the shop's own: no other shop sells on it.
    variant_id = bazaar.staff.get(f"/admin/catalog/products/{product_id}").json()["variants"][0][
        "id"
    ]
    offered = bazaar.b.post(
        f"/seller/{bazaar.b_id}/offers",
        json={"variant_id": variant_id, "condition": "new", "price_santim": 100_000,
              "quantity": 1, "offers_shop_collection": True},
    )  # fmt: skip
    assert (offered.status_code, error_code(offered)) == (404, "variant_not_found")
    # Made to order is for a shop's own listing only.
    on_shared = bazaar.b.post(
        f"/seller/{bazaar.b_id}/offers",
        json={"variant_id": bazaar.v256, "condition": "new", "price_santim": 100_000,
              "quantity": 0, "offers_shop_collection": True, "made_to_order_days": 3},
    )  # fmt: skip
    assert on_shared.status_code == 422
    # A listing is the shop's alone: it never merges with the shared catalogue.
    merged = bazaar.staff.post(
        f"/admin/catalog/products/{product_id}/merge",
        json={"into_product_id": bazaar.product["id"]},
    )
    assert (merged.status_code, error_code(merged)) == (409, "product_is_a_listing")
    assert _detail(bazaar.a, bazaar.a_id, product_id)["title_en"] == "Hand-woven cotton gabi"


# -- moderated afterwards ------------------------------------------------------------------


def test_staff_see_each_new_listing_with_its_reports_and_take_one_down(bazaar: Bazaar) -> None:
    gabi = make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"])
    scarf = make_listing(
        bazaar.b, bazaar.b_id, bazaar.catalog["electronics"], title_en="Silk scarf",
        made_to_order_days=4, quantity=0,
    )  # fmt: skip
    visitor = ApiClient()
    # "Report this listing" is the existing report, on the listing or its offer.
    for target_type, target_id in (("product", gabi["product_id"]), ("offer", gabi["offer_id"])):
        reported = visitor.post(
            "/reports",
            json={"target_type": target_type, "target_id": target_id, "reason": "prohibited"},
        )
        assert reported.status_code == 201, reported.text

    rows = bazaar.staff.get("/admin/offers/listings").json()
    assert [(r["product_id"], r["store_slug"], r["open_reports"], r["made_to_order_days"],
             r["shown_to_buyers"]) for r in rows] == [
        (scarf["product_id"], "beta", 0, 4, True),
        (gabi["product_id"], "alpha", 2, None, True),
    ]  # fmt: skip
    assert all(r["thumb_url"] for r in rows)
    # Shops do not see this list.
    assert bazaar.a.get("/admin/offers/listings").status_code in (401, 403)

    # The existing take-down: the listing leaves buyers' sight, the shop
    # sees why, and it cannot be changed back.
    down = bazaar.staff.post(
        f"/admin/offers/{gabi['offer_id']}/remove", json={"reason": "A copy of a famous brand"}
    )
    assert down.status_code == 200, down.text
    # Not only what it costs: nothing of it is shown any more (D-133).
    for page in ("", "/offers", "/images"):
        gone = visitor.get(f"/catalog/products/{gabi['slug']}{page}")
        assert (gone.status_code, error_code(gone)) == (404, "product_not_found"), page
    detail = _detail(bazaar.a, bazaar.a_id, gabi["product_id"])
    assert (detail["offer_status"], detail["removed_by_staff"], detail["shown_to_buyers"]) == (
        "removed", True, False,
    )  # fmt: skip
    changed = bazaar.a.patch(
        f"/seller/{bazaar.a_id}/listings/{gabi['product_id']}", json={"title_en": "Gabi"}
    )
    assert (changed.status_code, error_code(changed)) == (409, "listing_not_editable")
    after = {r["product_id"]: r for r in bazaar.staff.get("/admin/offers/listings").json()}
    assert after[gabi["product_id"]]["offer_status"] == "removed"


# -- the starting category tree and banned words ----------------------------------------------


def test_the_starting_categories_and_banned_words_are_added_beside_what_exists(
    bazaar: Bazaar, migrator_engine: Engine, db: DbSession
) -> None:
    migration = _migration()
    before = _categories(bazaar.staff, "/admin/catalog/categories")
    assert set(before) == {"electronics", "phones"}

    added_categories, added_terms = _seed(migrator_engine)
    # Electronics and Phones already existed: kept exactly as they were.
    assert added_categories == len(migration.STARTER_CATEGORIES) - 2
    assert added_terms == len(migration.STARTER_BANNED_TERMS)
    after = _categories(bazaar.staff, "/admin/catalog/categories")
    for slug in ("electronics", "phones"):
        assert (after[slug]["id"], after[slug]["path"]) == (
            before[slug]["id"],
            before[slug]["path"],
        )
    assert after["computers"]["path"] == "electronics/computers"
    tops = [node["slug"] for node in bazaar.staff.get("/admin/catalog/categories").json()]
    for broad in ("electronics", "fashion", "home", "beauty", "vehicles-and-parts",
                  "handmade-and-crafts", "other"):  # fmt: skip
        assert broad in tops
    assert after["car-parts"]["path"] == "vehicles-and-parts/car-parts"
    # The phone product is where it was, and still for sale.
    assert ApiClient().get(f"/catalog/products/{bazaar.product['slug']}").status_code == 200
    # Each category has both names.
    assert (
        db.scalar(
            text(
                "select count(*) from categories c where (select count(*) from "
                "category_translations t where t.category_id = c.id) <> 2"
            )
        )
        == 0
    )
    # Safe to run again: nothing is added twice, nothing is changed.
    assert _seed(migrator_engine) == (0, 0)

    # Staff edit the tree as before: rename one, hide one.
    renamed = bazaar.staff.patch(
        f"/admin/catalog/categories/{after['perfume']['id']}", json={"name_en": "Perfume and oud"}
    )
    assert renamed.status_code == 200, renamed.text
    hidden = bazaar.staff.patch(
        f"/admin/catalog/categories/{after['other']['id']}", json={"is_active": False}
    )
    assert hidden.status_code == 200, hidden.text
    public = _categories(ApiClient(), "/catalog/categories?lang=en")
    assert public["perfume"]["name"] == "Perfume and oud"
    assert "other" not in public
    # And the banned words as before: one taken off the list, one added.
    terms = {t["term"]: t for t in bazaar.staff.get("/admin/catalog/restricted-terms").json()}
    assert len(terms) == len(migration.STARTER_BANNED_TERMS)
    gone = bazaar.staff.delete(f"/admin/catalog/restricted-terms/{terms['mdma']['id']}")
    assert gone.status_code == 200, gone.text
    new = bazaar.staff.post("/admin/catalog/restricted-terms", json={"term": "tiger skin"})
    assert new.status_code == 201, new.text


def test_the_starting_banned_words_are_stored_the_way_the_check_reads_them() -> None:
    """The migration stores each word already normalised; the check
    normalises the listing's words the same way, so the two must agree."""
    migration = _migration()
    for term, normalized, reason in migration.STARTER_BANNED_TERMS:
        assert normalize_text(term) == normalized, term
        assert reason in {
            "weapons", "drugs", "counterfeit", "stolen", "pirated software", "adult content",
            "protected wildlife",
        }  # fmt: skip
    normalised = [n for _, n, _ in migration.STARTER_BANNED_TERMS]
    assert len(set(normalised)) == len(normalised)
    slugs = [slug for slug, *_ in migration.STARTER_CATEGORIES]
    assert len(set(slugs)) == len(slugs)
    # Parents come before their children.
    seen: set[str] = set()
    for slug, parent, *_ in migration.STARTER_CATEGORIES:
        assert parent is None or parent in seen, slug
        seen.add(slug)
