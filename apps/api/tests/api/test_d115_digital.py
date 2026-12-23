"""Digital products (D-115), through the real API.

The founder's rules (3 December 2026, part 3), each proven here:

* a shop lists a digital item delivered as a file MarkX keeps (a photo, a
  document, an e-book or music, recognised from its own bytes, up to
  20 MB), a licence key or code, or the shop's own download link. Program
  files are refused: software is sold as a key or the shop's own link;
* there is no online payment: the buyer orders, the shop confirms, the
  buyer pays the shop directly, the shop records the payment, and MarkX at
  once releases the file, key or link on the buyer's order page and in
  Telegram. For a digital order, the recorded payment comes before the
  release;
* a download link expires, and works only for the buyer it was made for;
* a digital order needs no delivery address or area, and the buyer reads
  exactly how it is paid and handed over before ordering;
* problems, reviews, staff take-downs and the not-your-own-shop rule work
  as for any order, and the list of things never sold applies.

Every test here fails on the code before D-115: a listing cannot be digital
there, so each is refused when it is made.
"""

from __future__ import annotations

import importlib.util
import io
import json
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.audit.models import AuditLog
from markx.notifications import texts
from markx.notifications.models import Notification, Outbox
from markx.notifications.push import read_dev_push_outbox
from markx.orders import digital, notice, service
from markx.orders.models import OrderItem
from markx.worker.runner import run_once
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    add_to_cart,
    image_bytes,
    make_listing,
    new_idempotency_key,
    say_where_buyers_pay,
)

PHOTO = image_bytes("PNG", (96, 64))
LINK = "https://downloads.example.com/markx/entoto-guide.pdf?token=abc123"
# A made-up licence key, labelled as such in the value itself (.gitleaks.toml, D-097).
KEY = "TEST-ONLY-ABCD-1234-EFGH-5678"
MIGRATION_0026 = (
    Path(__file__).resolve().parents[2]
    / "migrations/versions/20261203_0900_seller_listings_and_made_to_order.py"
)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    made = Bazaar(db)
    # A shop accepts a digital order only once its owner has written where
    # buyers pay (D-132, `test_d132_paying_for_a_digital_item.py`).
    say_where_buyers_pay(made.a, made.a_id)
    return made


def _digital(bazaar: Bazaar, kind: str, **overrides: Any) -> dict[str, Any]:
    """A digital listing of Alpha's, as the phone form sends it."""
    body: dict[str, Any] = {
        "title_en": "Sunrise over Entoto, a digital photo",
        "description_en": "A high-resolution photo of the sunrise over Entoto.",
        "digital_delivery": kind,
        "quantity": 0,
        "handmade": False,
        "price_santim": 15_000,
        "delivers_by_seller_rider": False,
        "offers_shop_collection": False,
        **overrides,
    }
    return make_listing(bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], **body)


def _upload(bazaar: Bazaar, product_id: str, data: bytes, name: str = "entoto.png") -> Any:
    return bazaar.a.post(
        f"/seller/{bazaar.a_id}/listings/{product_id}/digital-file",
        params={"lang": "en"},
        files={"file": (name, data, "application/octet-stream")},
    )


def _detail(bazaar: Bazaar, product_id: str) -> dict[str, Any]:
    response = bazaar.a.get(f"/seller/{bazaar.a_id}/listings/{product_id}", params={"lang": "en"})
    assert response.status_code == 200, response.text
    return dict(response.json())


def _quote(buyer: ApiClient, **body: Any) -> Any:
    return buyer.post("/checkout/quote", params={"lang": "en"}, json={"deliveries": [], **body})


def _place(buyer: ApiClient, payment_method: str = "telebirr", **body: Any) -> Any:
    quote = _quote(buyer, **body)
    assert quote.status_code == 200, quote.text
    return buyer.post(
        "/checkout",
        json={
            "deliveries": [],
            "payment_method": payment_method,
            "expected_total_santim": quote.json()["grand_total_santim"],
            "idempotency_key": new_idempotency_key(),
            **body,
        },
    )


class Bought:
    """One buyer's order of one digital listing, accepted by the shop."""

    def __init__(self, bazaar: Bazaar, offer_id: str, *, phone: str | None = None) -> None:
        self.bazaar = bazaar
        self.buyer, _ = bazaar.buyer(phone)
        add_to_cart(self.buyer, offer_id)
        placed = _place(self.buyer)
        assert placed.status_code == 201, placed.text
        self.order = placed.json()
        self.order_id = self.order["id"]
        (part,) = self.order["seller_orders"]
        self.part_id = part["id"]
        (item,) = part["items"]
        self.item_id = item["id"]
        self.shop = f"/seller/{bazaar.a_id}/orders/{self.part_id}"
        self.mine = f"/me/orders/{self.order_id}/seller-orders/{self.part_id}"
        confirmed = bazaar.a.post(f"{self.shop}/confirm", json={})
        assert confirmed.status_code == 200, confirmed.text

    def pay(self, **body: Any) -> Any:
        return self.bazaar.a.post(f"{self.shop}/payment", json={"method": "telebirr", **body})

    def item(self) -> dict[str, Any]:
        response = self.buyer.get(f"/me/orders/{self.order_id}", params={"lang": "en"})
        assert response.status_code == 200, response.text
        (part,) = response.json()["seller_orders"]
        (item,) = part["items"]
        return dict(item)

    def part(self) -> dict[str, Any]:
        response = self.buyer.get(f"/me/orders/{self.order_id}", params={"lang": "en"})
        (part,) = response.json()["seller_orders"]
        return dict(part)

    def link(self, client: ApiClient | None = None) -> Any:
        return (client or self.buyer).post(
            f"/me/orders/{self.order_id}/items/{self.item_id}/download-link"
        )

    def open(self, url: str, client: ApiClient | None = None) -> Any:
        return (client or self.buyer).http.get(url, follow_redirects=False)


def _user(db: DbSession, phone: str) -> User:
    user = db.scalar(select(User).where(User.phone == phone))
    assert user is not None
    return user


def test_a_shop_sells_a_digital_photo_and_its_buyer_downloads_it_once_the_payment_is_recorded(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = _digital(bazaar, "file")
    product_id, offer_id, slug = listing["product_id"], listing["offer_id"], listing["slug"]
    # Waiting for its file: on sale to nobody yet.
    assert (listing["digital_delivery"], listing["offer_status"], listing["shown_to_buyers"]) == (
        "file", "paused", False,
    )  # fmt: skip
    visitor = ApiClient()
    assert visitor.get(f"/catalog/products/{slug}/offers").json()["offers"] == []

    added = _upload(bazaar, product_id, PHOTO, name="Entoto sunrise.png")
    assert added.status_code == 200, added.text
    shown = added.json()
    assert (shown["offer_status"], shown["shown_to_buyers"]) == ("active", True)
    assert shown["digital_file"]["file_name"] == "Entoto sunrise.png"
    assert (shown["digital_file"]["content_type"], shown["digital_file"]["size_bytes"]) == (
        "image/png", len(PHOTO),
    )  # fmt: skip
    # Buyers see a digital item that is always available, and nothing of the file.
    (offer,) = visitor.get(f"/catalog/products/{slug}/offers").json()["offers"]
    assert (offer["digital_delivery"], offer["in_stock"], offer["available"]) == ("file", True, 5)
    assert "digital/" not in visitor.get(f"/catalog/products/{slug}").text
    run_once(datetime.now(UTC), jobs=())  # the search documents
    found = visitor.get("/search", params={"q": "Entoto digital photo"}).json()["results"]
    assert [card["slug"] for card in found] == [slug]

    buyer, _ = bazaar.buyer()
    cart = add_to_cart(buyer, offer_id)
    assert cart["is_digital"] is True
    ((line,),) = [group["items"] for group in cart["groups"]]
    assert (line["digital_delivery"], line["problem"]) == ("file", None)
    # One copy at a time.
    two = buyer.put(f"/cart/items/{offer_id}", json={"quantity": 2})
    assert (two.status_code, error_code(two)) == (422, "digital_one_copy")

    # No address, no area: the review step says exactly how it works.
    quote = _quote(buyer)
    assert quote.status_code == 200, quote.text
    reviewed = quote.json()
    assert (reviewed["is_digital"], reviewed["zone_code"], reviewed["delivery_total_santim"]) == (
        True, None, 0,
    )  # fmt: skip
    assert (reviewed["groups"][0]["delivery_method"], reviewed["groups"][0]["delivery_fee_santim"]) == (
        "digital", 0,
    )  # fmt: skip
    words = reviewed["notice"]
    assert words["version"] == notice.DIGITAL_VERSION
    assert len(words["points"]) == 5
    assert "Abebe Electronics PLC" in words["points"][0]
    assert "no delivery address" in words["points"][1]
    assert "Cash is not used" in words["points"][2]
    assert f"for {digital.DOWNLOAD_LINK_SECONDS // 60} minutes" in words["points"][3]
    assert "within 72 hours" in words["points"][4]
    # Cash at the door has no door: refused.
    cash = _place(buyer, payment_method="cash")
    assert (cash.status_code, error_code(cash)) == (422, "digital_payment_method")

    placed = _place(buyer, payment_method="telebirr")
    assert placed.status_code == 201, placed.text
    order = placed.json()
    assert order["is_digital"] is True
    assert order["address"]["digital"] is True
    assert order["address"]["area_name_en"] is None
    (part,) = order["seller_orders"]
    (item,) = part["items"]
    assert (item["digital_delivery"], item["can_download"], item["digital_released_at"]) == (
        "file", False, None,
    )  # fmt: skip
    shop = f"/seller/{bazaar.a_id}/orders/{part['id']}"
    mine_link = f"/me/orders/{order['id']}/items/{item['id']}/download-link"
    # Nothing to download before the payment is recorded.
    early = buyer.post(mine_link)
    assert (early.status_code, error_code(early)) == (404, "download_not_available")
    # Released only by the recorded payment: never by "ready".
    assert bazaar.a.post(f"{shop}/confirm", json={}).status_code == 200
    ready = bazaar.a.post(f"{shop}/ready")
    assert (ready.status_code, error_code(ready)) == (409, "digital_released_by_payment")
    notified = [n["template"] for n in buyer.get("/me/notifications").json()]
    assert "order.digital_confirmed" in notified

    paid = bazaar.a.post(f"{shop}/payment", json={"method": "telebirr"})
    assert paid.status_code == 200, paid.text
    assert (paid.json()["status"], paid.json()["paid_method"]) == ("delivered", "telebirr")
    # The shop's page never shows a download.
    assert paid.json()["items"][0]["can_download"] is False

    (part,) = buyer.get(f"/me/orders/{order['id']}", params={"lang": "en"}).json()["seller_orders"]
    (item,) = part["items"]
    assert part["status"] == "delivered"
    assert (item["can_download"], item["digital_file_name"], item["digital_size_bytes"]) == (
        True, "Entoto sunrise.png", len(PHOTO),
    )  # fmt: skip
    assert item["digital_released_at"] is not None
    notified = [n["template"] for n in buyer.get("/me/notifications").json()]
    assert "order.digital_released" in notified

    issued = buyer.post(mine_link)
    assert issued.status_code == 200, issued.text
    url = issued.json()["url"]
    assert url.startswith(f"/api/v1/downloads/{item['id']}?expires=")
    downloaded = buyer.http.get(url, follow_redirects=False)
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.content == PHOTO
    assert downloaded.headers["content-type"] == "image/png"
    assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert "Entoto" in downloaded.headers["content-disposition"]
    assert downloaded.headers["x-content-type-options"] == "nosniff"
    assert downloaded.headers["cache-control"] == "private, no-store"
    assert "sandbox" in downloaded.headers["content-security-policy"]
    downloads = db.scalars(select(AuditLog).where(AuditLog.action == "digital.download")).all()
    assert [row.target_id for row in downloads] == [item["id"]]

    # As for any delivered order: the buyer confirms and reviews it.
    received = buyer.post(f"/me/orders/{order['id']}/seller-orders/{part['id']}/confirm-received")
    assert received.status_code == 200, received.text
    review = buyer.post(
        f"/me/orders/{order['id']}/items/{item['id']}/review",
        json={"product_rating": 5, "seller_rating": 5, "body": "A beautiful, sharp photo."},
    )
    assert review.status_code == 201, review.text
    # A completed order's file can still be downloaded.
    assert buyer.http.get(buyer.post(mine_link).json()["url"]).content == PHOTO


def test_a_download_link_works_only_for_its_buyer_and_only_until_it_expires(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = _digital(bazaar, "file")
    assert _upload(bazaar, listing["product_id"], PHOTO).status_code == 200
    bought = Bought(bazaar, listing["offer_id"])
    assert bought.pay().status_code == 200
    url = bought.link().json()["url"]

    # Nobody signed in, another buyer, and the shop itself: all refused.
    assert bought.open(url, ApiClient()).status_code == 401
    other, _ = bazaar.buyer()
    refused = bought.open(url, other)
    assert (refused.status_code, refused.json()["error"]["code"]) == (403, "download_link_invalid")
    assert bought.open(url, bazaar.a).status_code in (401, 403)
    # Another buyer cannot ask for a link to this line either.
    stranger = other.post(f"/me/orders/{bought.order_id}/items/{bought.item_id}/download-link")
    assert (stranger.status_code, error_code(stranger)) == (404, "download_not_available")

    # A changed signature or expiry is refused; so is a link past its time.
    parts = parse_qs(urlsplit(url).query)
    expires, signature = int(parts["expires"][0]), parts["signature"][0]
    base = f"/api/v1/downloads/{bought.item_id}"
    tampered = f"{base}?expires={expires + 60}&signature={signature}"
    assert bought.open(tampered).status_code == 403
    forged = f"{base}?expires={expires}&signature={'A' * len(signature)}"
    assert bought.open(forged).status_code == 403
    assert bought.open(url).status_code == 200

    real_now = digital._now
    later = real_now() + timedelta(seconds=digital.DOWNLOAD_LINK_SECONDS + 1)
    try:
        digital._now = lambda: later  # type: ignore[assignment]
        expired = bought.open(url)
    finally:
        digital._now = real_now  # type: ignore[assignment]
    assert (expired.status_code, expired.json()["error"]["code"]) == (403, "download_link_invalid")
    # A new link can be asked for at any time.
    assert bought.open(bought.link().json()["url"]).content == PHOTO


def test_a_licence_key_is_typed_with_the_payment_and_reaches_only_its_buyer(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = _digital(bazaar, "key", title_en="Office suite licence key")
    # A key listing is on sale at once: the key is typed for each buyer.
    shown = _detail(bazaar, listing["product_id"])
    assert (shown["offer_status"], shown["shown_to_buyers"]) == ("active", True)
    bought = Bought(bazaar, listing["offer_id"], phone="0911555077")
    user = _user(db, "+251911555077")
    user.telegram_id = user.bound_telegram_id = 4242
    user.telegram_linked_at = datetime.now(UTC)
    db.commit()

    missing = bought.pay()
    assert (missing.status_code, error_code(missing)) == (422, "digital_key_required")
    two_lines = bought.pay(digital_keys={bought.item_id: "ABCD\nEFGH"})
    assert (two_lines.status_code, error_code(two_lines)) == (422, "digital_key_required")
    wrong_line = bought.pay(digital_keys={bazaar.a128["id"]: KEY, bought.item_id: KEY})
    assert (wrong_line.status_code, error_code(wrong_line)) == (422, "digital_key_not_accepted")
    # Nothing was released by a refused attempt.
    assert bought.part()["status"] == "confirmed"

    paid = bought.pay(digital_keys={bought.item_id: f"  {KEY}  "})
    assert paid.status_code == 200, paid.text
    # The shop's own page and the order lists never show the key.
    assert KEY not in paid.text
    assert KEY not in bought.buyer.get("/me/orders").text
    item = bought.item()
    assert (item["digital_key"], item["can_download"]) == (KEY, False)
    # A key line has nothing to download.
    assert bought.link().status_code == 404

    # Kept encrypted, and written nowhere else: not in the audit log, the
    # notification or its outbox row.
    stored = db.scalar(
        select(OrderItem.digital_key_encrypted).where(OrderItem.id == bought.item_id)
    )
    assert stored is not None
    assert KEY.encode() not in stored
    for table in ("audit_log", "notifications", "outbox", "order_status_events"):
        dump = db.execute(text(f"select string_agg(t::text, ' ') from {table} t")).scalar_one()
        assert KEY not in (dump or ""), table
    assert db.scalar(
        select(Notification.id).where(Notification.template == "order.digital_released")
    )
    assert db.scalar(select(Outbox.id))

    # In Telegram, the buyer's message carries the key, read when it is sent.
    run_once(datetime.now(UTC), jobs=())
    (sent,) = [
        m for m in read_dev_push_outbox()
        if m["telegram_id"] == 4242 and m["template"] == "order.digital_released"
    ]  # fmt: skip
    words = texts.render_telegram(sent["template"], sent["params"], sent["language"])
    line = texts.DIGITAL_KEY_LINE[sent["language"]].replace("{key}", KEY)
    assert words.endswith(f"\n{line}")
    assert sent["reply_markup"]["inline_keyboard"][0][0]["url"].endswith(
        f"/orders/{bought.order_id}"
    )
    # ... and never in an SMS: the order code only.
    assert KEY not in texts.render("order.digital_released", sent["params"], "en")
    dump = db.execute(text("select string_agg(t::text, ' ') from notifications t")).scalar_one()
    assert KEY not in (dump or "")


def test_a_shops_own_link_is_kept_hidden_and_opened_through_markx_by_its_buyer(
    bazaar: Bazaar, db: DbSession
) -> None:
    for bad in (
        "http://downloads.example.com/a.pdf",
        "https://user:secret@downloads.example.com/a.pdf",
        "javascript:alert(1)",
        "https://localhost/a.pdf",
        "https://downloads.example.com/a b.pdf",
    ):
        refused = bazaar.a.post(
            f"/seller/{bazaar.a_id}/listings",
            params={"lang": "en"},
            data={"listing": json.dumps({
                "category_id": bazaar.catalog["electronics"], "title_en": "A guide",
                "description_en": "A guide, as a download.", "price_santim": 5_000,
                "digital_delivery": "link", "digital_link": bad, "accepts_banned_list": True,
            })},
            files=[("photos", ("p.png", PHOTO, "image/png"))],
        )  # fmt: skip
        assert refused.status_code == 422, (bad, refused.text)
    listing = _digital(bazaar, "link", title_en="Entoto walking guide", digital_link=LINK)
    shown = _detail(bazaar, listing["product_id"])
    assert (shown["offer_status"], shown["shown_to_buyers"], shown["digital_link"]) == (
        "active", True, LINK,
    )  # fmt: skip
    visitor = ApiClient()
    assert LINK not in visitor.get(f"/catalog/products/{listing['slug']}/offers").text
    assert LINK not in visitor.get(f"/catalog/products/{listing['slug']}").text
    stored = db.execute(text("select link_encrypted from digital_assets")).scalar_one()
    assert LINK.encode() not in stored

    bought = Bought(bazaar, listing["offer_id"])
    assert LINK not in bought.buyer.get(f"/me/orders/{bought.order_id}").text
    assert bought.pay().status_code == 200
    item = bought.item()
    assert (item["can_download"], item["digital_key"]) == (True, None)
    assert LINK not in bought.buyer.get(f"/me/orders/{bought.order_id}").text
    opened = bought.open(bought.link().json()["url"])
    assert (opened.status_code, opened.headers["location"]) == (302, LINK)
    assert opened.headers["referrer-policy"] == "no-referrer"

    # A new link serves later orders; the first buyer keeps the one released to them.
    newer = "https://downloads.example.com/markx/entoto-guide-v2.pdf"
    changed = bazaar.a.put(
        f"/seller/{bazaar.a_id}/listings/{listing['product_id']}/digital-link",
        json={"link": newer},
    )
    assert changed.status_code == 200, changed.text
    assert bought.open(bought.link().json()["url"]).headers["location"] == LINK
    later = Bought(bazaar, listing["offer_id"])
    assert later.pay().status_code == 200
    assert later.open(later.link().json()["url"]).headers["location"] == newer


def test_only_photos_documents_e_books_and_music_are_kept_never_programs(bazaar: Bazaar) -> None:
    listing = _digital(bazaar, "file", title_en="Coffee ceremony e-book")
    product_id = listing["product_id"]

    def refused(data: bytes, name: str = "file.bin") -> tuple[int, str]:
        response = _upload(bazaar, product_id, data, name)
        return response.status_code, error_code(response)

    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as zipped:
        zipped.writestr("setup.exe", b"MZ" + b"\0" * 64)
    assert refused(b"MZ\x90\x00" + b"\0" * 200, "photo.jpg") == (422, "digital_file_type")
    assert refused(b"\x7fELF" + b"\0" * 200, "song.mp3") == (422, "digital_file_type")
    assert refused(archive.getvalue(), "book.epub") == (422, "digital_file_type")
    assert refused(b"#!/bin/sh\necho hi\n", "notes.pdf") == (422, "digital_file_type")
    assert refused(b"") == (422, "digital_file_empty")
    too_large = b"%PDF-1.7\n" + b"0" * 20_000_000
    assert refused(too_large, "big.pdf") == (422, "digital_file_too_large")
    # Still waiting for a file it may sell.
    assert _detail(bazaar, product_id)["offer_status"] == "paused"

    epub = io.BytesIO()
    with zipfile.ZipFile(epub, "w") as book:
        book.writestr(
            zipfile.ZipInfo("mimetype"), "application/epub+zip", compress_type=zipfile.ZIP_STORED
        )
        book.writestr("OEBPS/content.opf", "<package/>")
    for data, name, kind in (
        (b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n", "guide.pdf", "application/pdf"),
        (b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\0" * 100, "song.mp3", "audio/mpeg"),
        (b"\xff\xfb\x90\x64" + b"\0" * 100, "track.mp3", "audio/mpeg"),
        (epub.getvalue(), "Coffee.epub", "application/epub+zip"),
        # The bytes decide, never the name: a picture called a program is a picture.
        (PHOTO, "photo.jpg.exe", "image/png"),
    ):
        added = _upload(bazaar, product_id, data, name)
        assert added.status_code == 200, (name, added.text)
        assert added.json()["digital_file"]["content_type"] == kind
    assert added.json()["digital_file"]["file_name"] == "photo.jpg.png"
    assert added.json()["offer_status"] == "active"
    # Only a file listing takes a file, and only the shop's own.
    key_listing = _digital(bazaar, "key", title_en="A game code")
    assert _upload(bazaar, key_listing["product_id"], PHOTO).status_code == 409
    beta = bazaar.b.post(
        f"/seller/{bazaar.b_id}/listings/{product_id}/digital-file",
        files={"file": ("x.png", PHOTO, "image/png")},
    )
    assert beta.status_code == 404


def _migration_0026() -> ModuleType:
    spec = importlib.util.spec_from_file_location("markx_migration_0026", MIGRATION_0026)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_digital_listing_is_new_never_made_to_order_and_never_a_banned_thing(
    bazaar: Bazaar, migrator_engine: Engine
) -> None:
    # The list of things never sold, added exactly as `alembic upgrade` adds it.
    with migrator_engine.begin() as connection:
        _migration_0026().seed_starter_lists(connection)

    def refused(**overrides: Any) -> tuple[int, str]:
        body = {
            "category_id": bazaar.catalog["electronics"], "title_en": "Photo pack",
            "description_en": "Ten photos of Addis Ababa.", "price_santim": 5_000,
            "digital_delivery": "file", "accepts_banned_list": True, **overrides,
        }  # fmt: skip
        response = bazaar.a.post(
            f"/seller/{bazaar.a_id}/listings",
            params={"lang": "en"},
            data={"listing": json.dumps(body)},
            files=[("photos", ("p.png", PHOTO, "image/png"))],
        )
        return response.status_code, error_code(response)

    assert refused(condition="used") == (422, "digital_is_new")
    assert refused(made_to_order_days=3) == (422, "digital_not_made_to_order")
    assert refused(digital_delivery="dvd") == (422, "validation_failed")
    assert refused(digital_link=LINK) == (422, "digital_link_not_accepted")
    assert refused(digital_delivery="link") == (422, "digital_link_invalid")
    assert refused(digital_delivery="key", title_en="Cracked software keys, cheap") == (
        422, "restricted_goods",
    )  # fmt: skip
    # Still a photo for buyers to see, like every listing (D-113).
    no_photo = bazaar.a.post(
        f"/seller/{bazaar.a_id}/listings",
        data={"listing": json.dumps({
            "category_id": bazaar.catalog["electronics"], "title_en": "Photo pack",
            "description_en": "Ten photos.", "price_santim": 5_000, "digital_delivery": "key",
            "accepts_banned_list": True,
        })},
    )  # fmt: skip
    assert no_photo.status_code == 422


def test_digital_items_are_ordered_alone_by_a_signed_in_buyer_and_never_by_their_own_shop(
    bazaar: Bazaar,
) -> None:
    listing = _digital(bazaar, "key", title_en="Language course code")
    offer_id = listing["offer_id"]
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, bazaar.a128["id"])
    mixed = buyer.put(f"/cart/items/{offer_id}", json={"quantity": 1})
    assert (mixed.status_code, error_code(mixed)) == (409, "cart_mixes_digital")
    assert buyer.delete(f"/cart/items/{bazaar.a128['id']}").status_code in (200, 204)
    add_to_cart(buyer, offer_id)
    carried = buyer.put(f"/cart/items/{bazaar.a128['id']}", json={"quantity": 1})
    assert (carried.status_code, error_code(carried)) == (409, "cart_mixes_digital")
    # A carried order still needs its address.
    other, _ = bazaar.buyer()
    add_to_cart(other, bazaar.a128["id"])
    no_address = _quote(other, deliveries=[{"store_slug": "alpha", "method": "seller_rider"}])
    assert (no_address.status_code, error_code(no_address)) == (422, "address_required")

    # A guest has no account to download into.
    guest = ApiClient()
    add_to_cart(guest, offer_id)
    guest_quote = guest.post(
        "/checkout/guest/quote",
        json={"guest": {"recipient_name": "Guest Buyer", "phone": "0911777001",
                        "delivery_area_id": bazaar.area_id,
                        "landmark": "Next to the Bole post office, green door"},
              "deliveries": []},
    )  # fmt: skip
    assert (guest_quote.status_code, error_code(guest_quote)) == (409, "digital_needs_account")

    # Not your own shop's listing, as for any offer.
    add_to_cart(bazaar.a, offer_id)
    own = _place(bazaar.a)
    assert (own.status_code, error_code(own)) == (403, "own_store")
    placed = _place(buyer)
    assert placed.status_code == 201, placed.text


def test_problems_take_downs_and_refunds_decide_whether_the_item_may_still_be_used(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = _digital(bazaar, "file", title_en="Wedding song, MP3")
    assert _upload(bazaar, listing["product_id"], b"ID3\x04\x00" + b"\0" * 300, "song.mp3").status_code == 200  # fmt: skip
    bought = Bought(bazaar, listing["offer_id"])
    assert bought.pay().status_code == 200
    url = bought.link().json()["url"]

    # A problem report keeps the file usable while staff look.
    problem = bought.buyer.post(
        f"{bought.mine}/problem",
        json={"problem_type": "not_as_described", "description": "The song stops after a minute."},
    )
    assert problem.status_code == 200, problem.text
    assert bought.part()["status"] == "disputed"
    assert bought.open(url).status_code == 200

    # Staff take the listing down: nothing more is handed out ...
    down = bazaar.staff.post(
        f"/admin/offers/{listing['offer_id']}/remove", json={"reason": "Not the shop's own song"}
    )
    assert down.status_code == 200, down.text
    assert bought.open(url).status_code == 403
    assert bought.item()["can_download"] is False
    assert bought.link().status_code == 404
    # ... until the hold is lifted.
    up = bazaar.staff.post(
        f"/admin/offers/{listing['offer_id']}/restore", json={"reason": "Licence shown"}
    )
    assert up.status_code == 200, up.text
    assert bought.open(bought.link().json()["url"]).status_code == 200

    # A refund ends it for good.
    refunded = bazaar.staff.post(
        f"/admin/orders/seller-orders/{bought.part_id}/resolve-problem",
        json={"decision": "seller_refunded", "reason": "The file is cut short."},
    )
    assert refunded.status_code == 200, refunded.text
    assert bought.part()["status"] == "refunded"
    assert bought.item()["can_download"] is False
    assert bought.link().status_code == 404
    assert bought.open(url).status_code == 403


def test_an_accepted_digital_order_nobody_pays_for_is_cancelled_after_the_fulfilment_days(
    bazaar: Bazaar, db: DbSession
) -> None:
    listing = _digital(bazaar, "key", title_en="Accounting course code")
    bought = Bought(bazaar, listing["offer_id"])
    hold = timedelta(days=14)  # orders.fulfilment_hold_days, as MarkX ships it
    assert (
        service.cancel_overdue_fulfilment(db, now=datetime.now(UTC) + hold - timedelta(hours=1))
        == 0
    )
    db.commit()
    assert bought.part()["status"] == "confirmed"
    assert (
        service.cancel_overdue_fulfilment(db, now=datetime.now(UTC) + hold + timedelta(minutes=1))
        == 1
    )
    db.commit()
    assert bought.part()["status"] == "cancelled"
    late = bought.pay(digital_keys={bought.item_id: KEY})
    assert (late.status_code, error_code(late)) == (409, "payment_not_recordable")
    # Paid first: never cancelled by the job.
    second = Bought(bazaar, listing["offer_id"])
    assert second.pay(digital_keys={second.item_id: KEY}).status_code == 200
    assert service.cancel_overdue_fulfilment(db, now=datetime.now(UTC) + 2 * hold) == 0
    db.commit()
    assert second.part()["status"] == "delivered"


def test_the_shop_records_a_digital_payment_only_once_it_accepted_and_never_as_cash(
    bazaar: Bazaar,
) -> None:
    listing = _digital(bazaar, "key", title_en="Photo editor licence")
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, listing["offer_id"])
    placed = _place(buyer, payment_method="bank_transfer")
    assert placed.status_code == 201, placed.text
    (part,) = placed.json()["seller_orders"]
    (item,) = part["items"]
    shop = f"/seller/{bazaar.a_id}/orders/{part['id']}"
    too_early = bazaar.a.post(f"{shop}/payment", json={"method": "bank_transfer",
                                                       "digital_keys": {item["id"]: KEY}})  # fmt: skip
    assert (too_early.status_code, error_code(too_early)) == (409, "payment_not_recordable")
    assert bazaar.a.post(f"{shop}/confirm", json={}).status_code == 200
    cash = bazaar.a.post(
        f"{shop}/payment", json={"method": "cash", "digital_keys": {item["id"]: KEY}}
    )
    assert (cash.status_code, error_code(cash)) == (422, "digital_payment_method")
    # Another shop cannot record it.
    beta = bazaar.b.post(f"/seller/{bazaar.b_id}/orders/{part['id']}/payment",
                         json={"method": "telebirr", "digital_keys": {item["id"]: KEY}})  # fmt: skip
    assert beta.status_code == 404
    paid = bazaar.a.post(f"{shop}/payment", json={"method": "bank_transfer",
                                                  "digital_keys": {item["id"]: KEY}})  # fmt: skip
    assert paid.status_code == 200, paid.text
    again = bazaar.a.post(f"{shop}/payment", json={"method": "bank_transfer",
                                                   "digital_keys": {item["id"]: KEY}})  # fmt: skip
    assert (again.status_code, error_code(again)) == (409, "already_paid")


def test_the_read_only_role_cannot_read_what_a_digital_listing_sells(db: DbSession) -> None:
    """Like the shops' payout accounts: the files and links of digital items
    are hidden from the read-only role used for reports."""
    can = db.execute(
        text(
            "select has_table_privilege('markx_readonly', 'digital_assets', 'select'), "
            "has_table_privilege('markx_readonly', 'offers', 'select')"
        )
    ).one()
    assert tuple(can) == (False, True)
