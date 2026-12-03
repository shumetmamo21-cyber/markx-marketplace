"""A buyer always sees a photo, and no sub-city is an empty heading (D-113),
through the real API.

The founder's rules, each proven here:

* a product is approved only once it has a photo, by the service and by the
  database; a buyer sees it only once that photo is ready;
* a product approved without a photo (before the rule, or after its last
  photo was taken down) stays approved, is hidden from buyers everywhere a
  buyer could meet it, and is listed for staff; a new photo shows it again;
* staff add, put in order and take down a product's photos;
* a seller's product suggestion carries at least one photo;
* the cart, orders, a store's price list and Telegram order messages carry
  the product's photo;
* a sub-city with no neighbourhood is never in the public area list.

Every test here fails on the code before D-113: approval needed no photo,
the visibility rule, the order endpoint, the photo fields and the Telegram
picture did not exist, and the area list returned every active sub-city.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import StaffRole, User
from markx.audit.models import AuditLog
from markx.catalog.models import Product
from markx.core import storage
from markx.core.config import get_config
from markx.notifications import push
from markx.notifications import service as notifications
from markx.notifications.push import read_dev_push_outbox
from markx.worker.runner import run_once
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_ready_photo,
    add_to_cart,
    checkout,
    image_bytes,
    make_catalog,
    make_product,
    make_seller,
    make_zone,
    phone_body,
    propose_product,
    render_picture,
    staff_client,
)

ADMIN = "0911000300"
SELLER = "0911000301"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _upload(staff: ApiClient, product_id: str) -> dict[str, Any]:
    """One catalogue photo, uploaded and left being prepared."""
    response = staff.post(
        f"/admin/catalog/products/{product_id}/images",
        files={"file": ("photo.png", image_bytes(), "image/png")},
    )
    assert response.status_code == 202, response.text
    return dict(response.json())


def _catalogue_photos(staff: ApiClient, product_id: str) -> list[dict[str, Any]]:
    pictures = staff.get(f"/admin/catalog/products/{product_id}/images").json()
    return [p for p in pictures if p["kind"] == "catalogue" and p["status"] != "removed"]


def _take_down(staff: ApiClient, image_id: str) -> None:
    response = staff.post(
        f"/admin/catalog/images/{image_id}/remove", json={"reason": "Not the real phone"}
    )
    assert response.status_code == 200, response.text


# -- approval needs a photo ------------------------------------------------------------


def test_a_product_is_approved_only_with_a_photo_and_shown_only_once_it_is_ready(
    db: DbSession,
) -> None:
    staff = staff_client(db, ADMIN, StaffRole.SUPER_ADMIN)
    catalog = make_catalog(staff)
    visitor = ApiClient()

    # Created as approved at once: refused, there is no photo yet.
    born_approved = staff.post("/admin/catalog/products", json=phone_body(catalog))
    assert born_approved.status_code == 409
    assert error_code(born_approved) == "product_photo_required"
    assert db.scalar(select(func.count()).select_from(Product)) == 0

    draft = make_product(staff, catalog, status="draft")
    refused = staff.post(f"/admin/catalog/products/{draft['id']}/approve")
    assert refused.status_code == 409
    assert error_code(refused) == "product_photo_required"

    # A photo taken down does not count.
    _take_down(staff, _upload(staff, draft["id"])["id"])
    assert error_code(staff.post(f"/admin/catalog/products/{draft['id']}/approve")) == (
        "product_photo_required"
    )

    # One being prepared is enough to approve; the buyer sees the product
    # only once the worker has made it ready.
    photo = _upload(staff, draft["id"])
    approved = staff.post(f"/admin/catalog/products/{draft['id']}/approve")
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["shown_to_buyers"] is False
    assert visitor.get(f"/catalog/products/{draft['slug']}").status_code == 404

    render_picture(photo["id"])
    assert visitor.get(f"/catalog/products/{draft['slug']}").status_code == 200
    shown = visitor.get(f"/catalog/products/{draft['slug']}/images").json()["catalogue"]
    assert [p["id"] for p in shown] == [photo["id"]]
    detail = staff.get(f"/admin/catalog/products/{draft['id']}").json()
    assert (detail["shown_to_buyers"], detail["photo_count"]) == (True, 1)


def test_the_database_refuses_an_approval_without_a_photo_and_keeps_older_approvals(
    db: DbSession,
) -> None:
    staff = staff_client(db, ADMIN, StaffRole.SUPER_ADMIN)
    catalog = make_catalog(staff)
    draft = make_product(staff, catalog, status="draft")
    # Whatever code tries it, the database itself says no (migration 0025).
    with pytest.raises(IntegrityError, match="approved only with a photo"):
        db.execute(
            text("update products set status = 'approved' where id = :id"), {"id": draft["id"]}
        )
    db.rollback()
    assert db.scalar(text("select status from products where id = :id"), {"id": draft["id"]}) == (
        "draft"
    )

    # A product already approved keeps its status when it has no photo any
    # more: the database checks only the moment of approval, so nothing
    # approved before the rule is changed or refused.
    earlier = make_product(
        staff, catalog, model="KJ5", name_am="ቴክኖ ስፓርክ 20", name_en="Tecno Spark 20"
    )
    (photo,) = _catalogue_photos(staff, earlier["id"])
    _take_down(staff, photo["id"])
    db.execute(
        text("update products set status = 'approved', updated_at = now() where id = :id"),
        {"id": earlier["id"]},
    )
    db.commit()
    assert db.scalar(text("select status from products where id = :id"), {"id": earlier["id"]}) == (
        "approved"
    )


# -- approved without a photo: hidden everywhere, listed for staff ------------------------


def test_an_approved_product_without_a_ready_photo_is_hidden_everywhere_until_one_is_added(
    bazaar: Bazaar,
) -> None:
    staff, product = bazaar.staff, bazaar.product
    slug, name = product["slug"], product["name"]
    visitor = ApiClient()
    buyer, _address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    report = {"target_type": "product", "reason": "counterfeit", "target_id": product["id"]}

    def seen_by_buyers() -> dict[str, Any]:
        cart = buyer.get("/cart").json()
        problems = [
            line["problem"] for group in cart["groups"] for line in group["items"]
        ]  # fmt: skip
        return {
            "page": visitor.get(f"/catalog/products/{slug}").status_code,
            "offers": visitor.get(f"/catalog/products/{slug}/offers").status_code,
            "pictures": visitor.get(f"/catalog/products/{slug}/images").status_code,
            "price history": visitor.get(f"/catalog/products/{slug}/price-history").status_code,
            "reviews": visitor.get(f"/catalog/products/{slug}/reviews").status_code,
            "search": [
                r["slug"] for r in visitor.get("/search", params={"q": name}).json()["results"]
            ],
            "category": [
                r["slug"]
                for r in visitor.get("/search", params={"category": "phones"}).json()["results"]
            ],
            "store": [
                r["product_slug"] for r in visitor.get("/catalog/stores/alpha/offers").json()
            ],
            "cart": problems,
        }

    shown = {
        "page": 200, "offers": 200, "pictures": 200, "price history": 200, "reviews": 200,
        "search": [slug], "category": [slug], "store": [slug, slug], "cart": [None],
    }  # fmt: skip
    hidden = {
        "page": 404, "offers": 404, "pictures": 404, "price history": 404, "reviews": 404,
        "search": [], "category": [], "store": [], "cart": ["product_not_available"],
    }  # fmt: skip
    run_once(datetime.now(UTC), jobs=())  # the search documents
    assert seen_by_buyers() == shown

    # Its only photo is taken down: still approved, hidden from buyers.
    (photo,) = _catalogue_photos(staff, product["id"])
    _take_down(staff, photo["id"])
    run_once(datetime.now(UTC), jobs=())
    assert seen_by_buyers() == hidden
    assert error_code(buyer.put(f"/cart/items/{bazaar.a256['id']}", json={"quantity": 1})) == (
        "offer_not_found"
    )
    assert error_code(visitor.post("/reports", json=report)) == "report_target_not_found"
    detail = staff.get(f"/admin/catalog/products/{product['id']}").json()
    assert (detail["status"], detail["shown_to_buyers"], detail["photo_count"]) == (
        "approved",
        False,
        0,
    )
    (row,) = staff.get("/admin/catalog/products", params={"missing_photo": True}).json()
    assert (row["id"], row["status"], row["shown_to_buyers"], row["photo_count"]) == (
        product["id"],
        "approved",
        False,
        0,
    )

    # A new photo, once ready, shows it everywhere again.
    add_ready_photo(staff, product["id"])
    run_once(datetime.now(UTC), jobs=())
    assert seen_by_buyers() == shown
    assert staff.get("/admin/catalog/products", params={"missing_photo": True}).json() == []
    assert visitor.post("/reports", json=report).status_code == 201


# -- staff put photos in order -----------------------------------------------------------


def test_staff_put_a_products_photos_in_order_and_the_first_is_the_one_buyers_see(
    db: DbSession,
) -> None:
    staff = staff_client(db, ADMIN, StaffRole.SUPER_ADMIN)
    catalog = make_catalog(staff)
    product = make_product(staff, catalog)
    other = make_product(staff, catalog, model="KJ5", name_am="ቴክኖ", name_en="Tecno Spark 20")
    for _ in range(2):
        add_ready_photo(staff, product["id"])
    first, second, third = (p["id"] for p in _catalogue_photos(staff, product["id"]))
    path = f"/admin/catalog/products/{product['id']}/images/order"

    reordered = staff.put(path, json={"image_ids": [third, first, second]})
    assert reordered.status_code == 200, reordered.text
    assert [p["id"] for p in reordered.json() if p["kind"] == "catalogue"] == [third, first, second]
    public = ApiClient().get(f"/catalog/products/{product['slug']}/images").json()["catalogue"]
    assert [p["id"] for p in public] == [third, first, second]
    run_once(datetime.now(UTC), jobs=())
    (card,) = [
        c
        for c in ApiClient().get("/search", params={"q": "Galaxy"}).json()["results"]
        if c["slug"] == product["slug"]
    ]
    assert card["thumb_url"] == public[0]["thumb_url"]

    # Every photo, each once, and only this product's.
    (foreign,) = _catalogue_photos(staff, other["id"])
    for wrong in ([third, first], [third, first, first], [third, first, foreign["id"]]):
        refused = staff.put(path, json={"image_ids": wrong})
        assert refused.status_code == 422, wrong
        assert error_code(refused) == "image_order_invalid"
    audits = db.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(AuditLog.action == "product_image.reorder", AuditLog.target_id == product["id"])
    )
    assert audits == 1

    # Only catalogue staff may: a seller is refused.
    seller, _ = make_seller(staff, SELLER, tin="0000000301", trade_name="Gamma")
    assert seller.put(path, json={"image_ids": [first, second, third]}).status_code in (401, 403)


# -- a seller's suggestion carries a photo -----------------------------------------------------


def test_a_sellers_suggestion_needs_at_least_one_photo(db: DbSession) -> None:
    staff = staff_client(db, ADMIN, StaffRole.SUPER_ADMIN)
    catalog = make_catalog(staff)
    seller, seller_id = make_seller(staff, SELLER, tin="0000000301", trade_name="Gamma")
    body = phone_body(catalog, model="KJ5", name_am="ቴክኖ ስፓርክ 20", name_en="Tecno Spark 20")
    path = f"/seller/{seller_id}/product-proposals"

    no_photo = seller.post(path, data={"product": json.dumps(body)})
    assert no_photo.status_code == 422
    assert error_code(no_photo) == "photo_required"
    assert seller.post(path, json=body).status_code == 422  # the old form, without photos
    too_many = propose_product(seller, seller_id, body, photos=13)  # the setting allows 12
    assert error_code(too_many) == "too_many_images"
    assert db.scalar(select(func.count()).select_from(Product)) == 0

    sent = propose_product(seller, seller_id, body, photos=2)
    assert sent.status_code == 201, sent.text
    photos = _catalogue_photos(staff, sent.json()["id"])
    assert [p["status"] for p in photos] == ["processing", "processing"]
    assert staff.post(f"/admin/catalog/products/{sent.json()['id']}/approve").status_code == 200


# -- photos in the cart, orders, a store's list and Telegram ---------------------------------


def test_the_cart_orders_and_a_stores_price_list_show_the_products_first_photo(
    bazaar: Bazaar,
) -> None:
    visitor = ApiClient()
    slug = bazaar.product["slug"]
    (photo,) = visitor.get(f"/catalog/products/{slug}/images").json()["catalogue"]
    thumb = photo["thumb_url"]
    assert thumb

    rows = visitor.get("/catalog/stores/alpha/offers").json()
    assert [r["thumb_url"] for r in rows] == [thumb, thumb]

    buyer, address = bazaar.buyer()
    cart = add_to_cart(buyer, bazaar.a128["id"])
    assert [line["thumb_url"] for g in cart["groups"] for line in g["items"]] == [thumb]
    placed = checkout(buyer, address, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    order = buyer.get(f"/me/orders/{placed.json()['id']}").json()
    (part,) = order["seller_orders"]
    assert [item["thumb_url"] for item in part["items"]] == [thumb]
    seen_by_shop = bazaar.a.get(f"/seller/{bazaar.a_id}/orders/{part['id']}").json()
    assert [item["thumb_url"] for item in seen_by_shop["items"]] == [thumb]


def test_a_telegram_order_message_carries_the_products_photo(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Telegram fetches a picture by its public https address; on a laptop
    # the pictures have a relative one, so this test gives them a domain.
    config = get_config().model_copy(
        update={"public_media_base_url": "https://media.markx.example"}
    )
    monkeypatch.setattr(storage, "get_config", lambda: config)
    buyer, address = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    placed = checkout(buyer, address, {"alpha": "seller_rider"})
    assert placed.status_code == 201, placed.text
    (part,) = placed.json()["seller_orders"]
    user = db.scalar(select(User).where(User.phone == "+251911555001"))
    assert user is not None
    user.telegram_id = user.bound_telegram_id = 4242
    user.telegram_linked_at = datetime.now(UTC)
    db.commit()

    no_such_order = str(uuid.uuid4())
    for seller_order_id in (part["id"], no_such_order):
        params = {
            "order_id": placed.json()["id"], "seller_order_id": seller_order_id,
            "order_code": placed.json()["code"],
        }  # fmt: skip
        notifications.notify(db, user.id, "order.seller_confirmed", params)
    db.commit()
    run_once(datetime.now(UTC), jobs=())
    sent = {
        m["params"]["seller_order_id"]: m.get("photo_url")
        for m in read_dev_push_outbox()
        if m["telegram_id"] == 4242 and m["template"] == "order.seller_confirmed"
    }
    slug = bazaar.product["slug"]
    (main, *_) = ApiClient().get(f"/catalog/products/{slug}/images").json()["catalogue"]
    assert main["main_url"].startswith("https://media.markx.example/")
    # The real order's message has its product's photo; one naming no real
    # order has none, and goes as text.
    assert sent == {part["id"]: main["main_url"], no_such_order: None}


def test_the_bot_api_sends_a_photo_with_the_text_and_falls_back_to_text_alone() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []
    answers: list[tuple[int, bytes]] = []

    def transport(url: str, headers: Any, body: bytes, timeout: float) -> tuple[int, bytes]:
        calls.append((url.rsplit("/", 1)[-1], json.loads(body)))
        return answers.pop(0) if answers else (200, b'{"ok": true, "result": {"message_id": 7}}')

    sender = push.BotApiPushSender(
        bot_token="123:TEST-ONLY", timeout_seconds=5, transport=transport
    )
    send = {
        "telegram_id": 4242, "template": "order.seller_confirmed", "language": "en",
        "params": {"order_code": "MX-7K3F9Q"}, "idempotency_key": "k",
    }  # fmt: skip
    photo = "https://media.markx.example/catalogue/a.webp"

    sender.send(**send, photo_url=photo)
    ((method, body),) = calls
    assert method == "sendPhoto"
    assert body["photo"] == photo
    assert "MX-7K3F9Q" in body["caption"]

    # Telegram refuses the picture: the same words go as a text message.
    calls.clear()
    answers.append((400, b'{"ok": false, "description": "Bad Request: wrong file"}'))
    sender.send(**send, photo_url=photo)
    assert [m for m, _ in calls] == ["sendPhoto", "sendMessage"]
    assert "MX-7K3F9Q" in calls[1][1]["text"]

    # No picture, or one not on https: text alone.
    for no_photo in (None, "http://media.markx.example/a.webp", "/api/v1/media/a.webp"):
        calls.clear()
        sender.send(**send, photo_url=no_photo)
        assert [m for m, _ in calls] == ["sendMessage"]


# -- no sub-city as an empty heading -------------------------------------------------------


def test_a_sub_city_without_a_neighbourhood_is_never_in_the_public_area_list(
    db: DbSession,
) -> None:
    staff = staff_client(db, ADMIN, StaffRole.SUPER_ADMIN)
    make_zone(staff, "bole")
    make_zone(staff, "yeka", areas=())
    lideta = make_zone(staff, "lideta", areas=("Lideta Market",))
    (area,) = lideta["areas"]
    assert (
        staff.patch(f"/admin/delivery/areas/{area['id']}", json={"is_active": False}).status_code
        == 200
    )

    def public() -> list[str]:
        return [zone["code"] for zone in ApiClient().get("/delivery/zones").json()]

    assert public() == ["bole"]
    # Staff still see every sub-city, to add the neighbourhoods it lacks.
    assert sorted(zone["code"] for zone in staff.get("/admin/delivery/zones").json()) == [
        "bole",
        "lideta",
        "yeka",
    ]
    assert (
        staff.patch(f"/admin/delivery/areas/{area['id']}", json={"is_active": True}).status_code
        == 200
    )
    assert sorted(public()) == ["bole", "lideta"]
