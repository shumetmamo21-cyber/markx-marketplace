"""Small builders for arranging test data through the real services."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any
from urllib.parse import urlencode

import pyotp
from sqlalchemy.orm import Session

from markx.accounts import service as accounts
from markx.accounts.models import StaffRole
from tests.conftest import ApiClient

STAFF_PASSWORD = "correct horse battery staple"


def make_staff(db: Session, phone: str, role: StaffRole = StaffRole.SUPER_ADMIN) -> str:
    """Create a staff account; returns its authenticator secret."""
    created = accounts.create_staff(
        db, raw_phone=phone, name="Staff Person", role=role, password=STAFF_PASSWORD,
        actor_user_id=None,
    )  # fmt: skip
    db.commit()
    return created.totp_secret


def staff_client(db: Session, phone: str, role: StaffRole = StaffRole.SUPER_ADMIN) -> ApiClient:
    """A signed-in staff browser, through the real password + authenticator sign-in."""
    secret = make_staff(db, phone, role)
    client = ApiClient()
    response = client.post(
        "/auth/staff/sign-in",
        json={"phone": phone, "password": STAFF_PASSWORD, "totp_code": pyotp.TOTP(secret).now()},
    )
    assert response.status_code == 200, response.text
    return client


def telegram_init_data(
    telegram_id: int, *, auth_date: int | None = None, bot_token: str | None = None, **extra: Any
) -> str:
    """Build start-up data exactly as Telegram signs it for a Mini App."""
    token = bot_token or os.environ["MARKX_TELEGRAM_BOT_TOKEN"]
    fields = {
        "auth_date": str(auth_date if auth_date is not None else int(time.time())),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(
            {"id": telegram_id, "first_name": "Abebe", **extra}, separators=(",", ":")
        ),
    }
    data_check_string = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, data_check_string.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def make_zone(
    staff: ApiClient,
    code: str = "bole",
    *,
    areas: tuple[str, ...] = ("Bole Medhanialem",),
    rider_fee: int | None = 15_000,
    courier_fee: int | None = 20_000,
) -> dict[str, Any]:
    """Create a delivery zone with areas and rates through the admin API."""
    response = staff.post(
        "/admin/delivery/zones",
        json={"code": code, "name_am": f"{code} (አማ)", "name_en": code.title()},
    )
    assert response.status_code == 201, response.text
    zone_id = response.json()["id"]
    for name in areas:
        created = staff.post(
            f"/admin/delivery/zones/{zone_id}/areas",
            json={"name_am": f"{name} (አማ)", "name_en": name},
        )
        assert created.status_code == 201, created.text
    for method, fee in (("seller_rider", rider_fee), ("partner_courier", courier_fee)):
        if fee is not None:
            put = staff.put(
                f"/admin/delivery/zones/{zone_id}/rates",
                json={"method": method, "fee_santim": fee, "promised_hours": 24},
            )
            assert put.status_code == 200, put.text
    zones = staff.get("/admin/delivery/zones").json()
    return next(z for z in zones if z["id"] == zone_id)


def make_catalog(staff: ApiClient) -> dict[str, Any]:
    """The launch wedge in miniature: Electronics > Phones, with typed attributes.

    storage and colour define variants; screen size is a required specification.
    Returns the ids tests need.
    """

    def post(path: str, body: dict[str, Any]) -> dict[str, Any]:
        response = staff.post(path, json=body)
        assert response.status_code == 201, response.text
        return dict(response.json())

    electronics = post(
        "/admin/catalog/categories",
        {"slug": "electronics", "name_am": "ኤሌክትሮኒክስ", "name_en": "Electronics"},
    )
    phones = post(
        "/admin/catalog/categories",
        {"slug": "phones", "name_am": "ስልኮች", "name_en": "Phones", "parent_id": electronics["id"]},
    )
    storage = post(
        "/admin/catalog/attributes",
        {
            "code": "storage", "data_type": "option", "name_am": "ማከማቻ", "name_en": "Storage",
            "options": [
                {"code": "128gb", "label_am": "128 ጊባ", "label_en": "128 GB"},
                {"code": "256gb", "label_am": "256 ጊባ", "label_en": "256 GB"},
            ],
        },
    )  # fmt: skip
    colour = post(
        "/admin/catalog/attributes",
        {
            "code": "colour", "data_type": "option", "name_am": "ቀለም", "name_en": "Colour",
            "options": [
                {"code": "black", "label_am": "ጥቁር", "label_en": "Black"},
                {"code": "blue", "label_am": "ሰማያዊ", "label_en": "Blue"},
            ],
        },
    )  # fmt: skip
    screen = post(
        "/admin/catalog/attributes",
        {
            "code": "screen_inches",
            "data_type": "number",
            "unit": "in",
            "name_am": "ስክሪን",
            "name_en": "Screen",
        },
    )
    os_attr = post(
        "/admin/catalog/attributes",
        {"code": "os", "data_type": "text", "name_am": "ሲስተም", "name_en": "Operating system"},
    )

    def attach(category: str, attribute: str, **flags: bool) -> None:
        response = staff.put(
            f"/admin/catalog/categories/{category}/attributes/{attribute}", json=flags
        )
        assert response.status_code == 200, response.text

    # Colour is set on Electronics and inherited by Phones.
    attach(electronics["id"], colour["id"], is_variant_defining=True, is_filterable=True)
    attach(
        phones["id"], storage["id"], is_variant_defining=True, is_filterable=True, is_required=True
    )
    attach(phones["id"], screen["id"], is_required=True)
    attach(phones["id"], os_attr["id"])
    samsung = post("/admin/catalog/brands", {"name": "Samsung"})
    return {
        "electronics": electronics["id"], "phones": phones["id"], "storage": storage["id"],
        "colour": colour["id"], "screen": screen["id"], "os": os_attr["id"], "samsung": samsung["id"],
    }  # fmt: skip


def phone_body(catalog: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    return {
        "category_id": catalog["phones"],
        "brand_id": catalog["samsung"],
        "model": "SM-A165F",
        "name_am": "ሳምሰንግ ጋላክሲ A16",
        "name_en": "Samsung Galaxy A16",
        "description_en": "A 6.7 inch phone.",
        "specs": {"screen_inches": 6.7, "os": "Android 14"},
        "variants": [
            {
                "attribute_values": {"storage": "128gb", "colour": "black"},
                "model_code": "A16-128-BK",
            },
            {"attribute_values": {"storage": "256gb", "colour": "black"}},
        ],
        "status": "approved",
        **overrides,
    }


def make_product(staff: ApiClient, catalog: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    """A product made the way staff make one. An approved product needs a
    photo first (D-113): it is created as a draft, given one ready photo
    through the staff picture upload, and then approved."""
    body = phone_body(catalog, **overrides)
    approve = body["status"] == "approved"
    if approve:
        body["status"] = "draft"
    response = staff.post("/admin/catalog/products", json=body)
    assert response.status_code == 201, response.text
    product = dict(response.json())
    if not approve:
        return product
    add_ready_photo(staff, product["id"])
    approved = staff.post(f"/admin/catalog/products/{product['id']}/approve")
    assert approved.status_code == 200, approved.text
    return dict(approved.json())


def add_ready_photo(staff: ApiClient, product_id: str) -> dict[str, Any]:
    """Upload one catalogue photo as staff and render it at once, as the
    worker would (D-062), touching no other job waiting in the outbox."""
    uploaded = staff.post(
        f"/admin/catalog/products/{product_id}/images",
        files={"file": ("photo.png", image_bytes(), "image/png")},
    )
    assert uploaded.status_code == 202, uploaded.text
    render_picture(str(uploaded.json()["id"]))
    return dict(uploaded.json())


def propose_product(
    client: ApiClient, seller_id: str, body: dict[str, Any], *, photos: int = 1
) -> Any:
    """A seller's product suggestion, sent as the form the site sends: the
    fields as JSON and at least one photo (D-113)."""
    files = [("photos", (f"photo-{i}.png", image_bytes(), "image/png")) for i in range(photos)]
    return client.post(
        f"/seller/{seller_id}/product-proposals",
        data={"product": json.dumps(body)},
        files=files or None,
    )


def render_product_pictures(product_id: str) -> None:
    """Render every picture of a product still being prepared, as the worker
    would, touching no other job (D-062, D-113)."""
    import uuid

    from sqlalchemy import select

    from markx.catalog.models import ProductImage
    from markx.core.db import session_scope

    with session_scope() as session:
        waiting = session.scalars(
            select(ProductImage.id).where(
                ProductImage.product_id == uuid.UUID(product_id),
                ProductImage.status == "processing",
            )
        ).all()
    for image_id in waiting:
        render_picture(str(image_id))


def render_picture(image_id: str) -> None:
    """Render one uploaded picture now and mark only its own job done."""
    import uuid
    from datetime import UTC, datetime

    from sqlalchemy import select

    from markx.core.db import session_scope
    from markx.images import service as images
    from markx.notifications.models import Outbox

    with session_scope() as session:
        rendered = images.render_product_image(session, uuid.UUID(image_id))
        assert rendered is not None, image_id
        assert rendered.status == "ready", image_id
        for row in session.scalars(
            select(Outbox)
            .where(Outbox.topic == images.TOPIC_RENDER, Outbox.status == "pending")
            .with_for_update()
        ):
            if row.payload.get("image_id") == image_id:
                row.status = "done"
                row.finished_at = datetime.now(UTC)


# -- sellers -------------------------------------------------------------------

REQUIRED_BUSINESS_DOCUMENTS = ("owner_id", "business_licence", "tin_certificate", "shop_photo")


def image_bytes(fmt: str = "PNG", size: tuple[int, int] = (64, 48)) -> bytes:
    """A real, decodable picture."""
    import io

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(buffer, fmt)
    return buffer.getvalue()


def application_body(**overrides: Any) -> dict[str, Any]:
    return {
        "kind": "business",
        "legal_name": "Abebe Electronics PLC",
        "trade_name": "Abebe Phones",
        "tin": "0012345678",
        "licence_number": "AA/14/2/000123/2018",
        "contact_phone": "0911000001",
        "shop_address": "Bole Medhanialem, Alem Building, shop 12",
        **overrides,
    }


def invite_seller(staff: ApiClient, phone: str) -> dict[str, Any]:
    response = staff.post("/admin/sellers/invitations", json={"phone": phone})
    assert response.status_code == 201, response.text
    return dict(response.json())


def upload_document(
    client: ApiClient, seller_id: str, doc_type: str, *, data: bytes | None = None, **form: Any
) -> Any:
    return client.post(
        f"/seller/{seller_id}/documents",
        data={"doc_type": doc_type, **form},
        files={"file": ("photo.png", data if data is not None else image_bytes(), "image/png")},
    )


def payout_body(**overrides: Any) -> dict[str, Any]:
    return {
        "kind": "bank",
        "provider_name": "Commercial Bank of Ethiopia",
        "account_name": "Abebe Electronics PLC",
        "account_number": "1000123456789",
        **overrides,
    }


def start_application(staff: ApiClient, phone: str, **overrides: Any) -> tuple[ApiClient, str]:
    """Invite a phone number, sign it in and open a draft application."""
    invite_seller(staff, phone)
    client = ApiClient()
    client.sign_in(phone)
    response = client.post("/seller/applications", json=application_body(**overrides))
    assert response.status_code == 201, response.text
    return client, str(response.json()["id"])


def submit_application(client: ApiClient, seller_id: str) -> None:
    """Upload the four business documents, add a payout account and submit."""
    for doc_type in REQUIRED_BUSINESS_DOCUMENTS:
        assert upload_document(client, seller_id, doc_type).status_code == 201
    assert client.put(f"/seller/{seller_id}/payout-account", json=payout_body()).status_code == 200
    response = client.post(f"/seller/{seller_id}/submit")
    assert response.status_code == 200, response.text


def approve_seller(staff: ApiClient, seller_id: str, level: int = 2) -> dict[str, Any]:
    """Accept every document and approve, the way operations staff do."""
    detail = staff.get(f"/admin/sellers/{seller_id}").json()
    for document in detail["documents"]:
        reviewed = staff.post(
            f"/admin/sellers/{seller_id}/documents/{document['id']}/review",
            json={"decision": "accepted"},
        )
        assert reviewed.status_code == 200, reviewed.text
    response = staff.post(
        f"/admin/sellers/{seller_id}/approve",
        json={
            "verification_level": level,
            "shop_visited": level >= 2,
            "payout_account_name_matches": True,
        },
    )
    assert response.status_code == 200, response.text
    return dict(response.json())


def make_seller(
    staff: ApiClient, phone: str, *, tin: str = "0012345678", level: int = 2, **overrides: Any
) -> tuple[ApiClient, str]:
    """A verified, trading seller. Returns its owner's browser and the seller id."""
    client, seller_id = start_application(staff, phone, tin=tin, **overrides)
    submit_application(client, seller_id)
    approve_seller(staff, seller_id, level)
    return client, seller_id


# -- offers --------------------------------------------------------------------


def offer_body(variant_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "variant_id": variant_id,
        "condition": "new",
        "price_santim": 1_850_000,
        "quantity": 5,
        "warranty_months": 12,
        "delivers_by_seller_rider": True,
        **overrides,
    }


def make_offer(
    client: ApiClient, seller_id: str, variant_id: str, **overrides: Any
) -> dict[str, Any]:
    response = client.post(f"/seller/{seller_id}/offers", json=offer_body(variant_id, **overrides))
    assert response.status_code == 201, response.text
    return dict(response.json())


# -- buyers and checkout ---------------------------------------------------------


def address_body(area_id: str, **overrides: Any) -> dict[str, Any]:
    return {
        "recipient_name": "Sara Bekele",
        "phone": "0911555001",
        "delivery_area_id": area_id,
        "landmark": "Behind Edna Mall, the blue gate",
        "driver_notes": "Call when you reach the gate",
        **overrides,
    }


def make_buyer(phone: str, area_id: str, **address: Any) -> tuple[ApiClient, str]:
    """A signed-in buyer with one saved address. Returns the browser and the address id."""
    client = ApiClient()
    client.sign_in(phone)
    response = client.post("/me/addresses", json=address_body(area_id, **address))
    assert response.status_code == 201, response.text
    return client, str(response.json()["id"])


def add_to_cart(client: ApiClient, offer_id: str, quantity: int = 1) -> dict[str, Any]:
    response = client.put(f"/cart/items/{offer_id}", json={"quantity": quantity})
    assert response.status_code == 200, response.text
    return dict(response.json())


def new_idempotency_key() -> str:
    import secrets

    return secrets.token_urlsafe(18)


def checkout(
    client: ApiClient,
    address_id: str,
    deliveries: dict[str, str],
    *,
    expected_total: int | None = None,
    key: str | None = None,
    payment_method: str = "cash",
) -> Any:
    """Quote, then place the order with the quoted total, as the web app would."""
    choices = [{"store_slug": slug, "method": method} for slug, method in deliveries.items()]
    if expected_total is None:
        quote = client.post(
            "/checkout/quote", json={"address_id": address_id, "deliveries": choices}
        )
        assert quote.status_code == 200, quote.text
        expected_total = quote.json()["grand_total_santim"]
    return client.post(
        "/checkout",
        json={
            "address_id": address_id,
            "deliveries": choices,
            "payment_method": payment_method,
            "expected_total_santim": expected_total,
            "idempotency_key": key or new_idempotency_key(),
        },
    )


# -- a shop's own listings (D-114) ------------------------------------------------


def listing_body(category_id: str, **overrides: Any) -> dict[str, Any]:
    """A shop's own listing as the phone form sends it (D-114): English only,
    the list of things never sold confirmed."""
    return {
        "category_id": category_id,
        "title_en": "Hand-woven cotton gabi",
        "description_en": "A warm cotton gabi, woven by hand.",
        "condition": "new",
        "handmade": True,
        "price_santim": 250_000,
        "quantity": 3,
        "delivers_by_seller_rider": True,
        "offers_shop_collection": True,
        "accepts_banned_list": True,
        **overrides,
    }


def create_listing(
    client: ApiClient, seller_id: str, body: dict[str, Any], *, photos: int = 1
) -> Any:
    """Send a listing the way the site does: the fields as JSON beside the
    photos, in one form."""
    files = [("photos", (f"photo-{i}.png", image_bytes(), "image/png")) for i in range(photos)]
    return client.post(
        f"/seller/{seller_id}/listings",
        params={"lang": "en"},
        data={"listing": json.dumps(body)},
        files=files or None,
    )


def make_listing(
    client: ApiClient, seller_id: str, category_id: str, *, photos: int = 1, **overrides: Any
) -> dict[str, Any]:
    """A live listing whose photos are ready, as buyers see it."""
    response = create_listing(
        client, seller_id, listing_body(category_id, **overrides), photos=photos
    )
    assert response.status_code == 201, response.text
    listing = dict(response.json())
    render_product_pictures(str(listing["product_id"]))
    return listing
