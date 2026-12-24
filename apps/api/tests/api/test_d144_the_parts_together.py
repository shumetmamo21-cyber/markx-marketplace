"""What the last look at all seven parts together found (D-144): one part's word or rule
that another part did not know.

Every test here fails on the code before D-144.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from markx.catalog.models import ProductRequest
from markx.notifications.models import Notification
from markx.offers.models import Inventory, Offer
from markx.ops import retention
from markx.sellers.models import Seller
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code

UNTIL = "2100-01-01T00:00:00Z"


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _ask(client: ApiClient, query: str) -> str:
    answer = client.post("/product-requests", json={"query": query})
    assert answer.status_code == 201, answer.text
    return str(answer.json()["id"])


def test_what_is_off_sale_for_old_prices_has_no_photo_on_a_card_and_is_on_no_list(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Its page stays, and says that nobody sells it now."""
    slug = bazaar.product["slug"]
    guest = ApiClient()

    def seen() -> tuple[int, bool]:
        listed = guest.get("/catalog/public-pages").json()["products"]
        images = guest.get(f"/catalog/products/{slug}/images").json()
        assert images["on_a_card"] is (slug in listed)  # what the page's head goes by
        assert len(images["catalogue"]) == 1
        return guest.get(f"/cards/products/{slug}.jpg").status_code, slug in listed

    offers = db.scalars(select(Offer.id).order_by(Offer.id)).all()
    assert seen() == (200, True)
    db.execute(update(Offer).where(Offer.id != offers[0]).values(status="stale"))
    db.commit()
    assert seen() == (200, True)  # the other shop still sells it
    db.execute(update(Offer).values(status="stale"))
    db.commit()
    assert seen() == (404, False)
    assert guest.get(f"/catalog/products/{slug}").status_code == 200
    # One press of a shop, and it is there again.
    assert bazaar.a.post(f"/seller/{bazaar.a_id}/offers/check-in", json={}).status_code == 200
    assert seen() == (200, True)
    # A shop that pauses its offers has not forgotten its prices.
    db.execute(update(Offer).values(status="paused"))
    db.commit()
    assert seen() == (200, True)


def test_markx_has_it_now_is_said_only_of_what_somebody_can_order(
    bazaar: Bazaar, db: DbSession
) -> None:
    buyer, _ = bazaar.buyer()
    asked = _ask(buyer, "Kettle")
    slug = bazaar.product["slug"]
    body = {"request_id": asked, "seen_until": UNTIL, "answer": "added", "product": slug}

    def refused() -> str:
        answer = bazaar.staff.post("/admin/product-requests/answer", json=body)
        assert answer.status_code == 422, answer.text
        return error_code(answer)

    db.execute(update(Offer).values(status="stale"))
    db.commit()
    assert refused() == "request_product_not_on_sale"
    db.execute(update(Offer).values(status="active"))
    db.execute(update(Inventory).values(on_hand=0, reserved=0))  # the last piece is gone
    db.commit()
    assert refused() == "request_product_not_on_sale"
    db.execute(update(Inventory).values(on_hand=1))
    db.execute(update(Seller).values(bill_paused_at=datetime.now(UTC)))
    db.commit()
    assert refused() == "request_product_not_on_sale"
    assert (
        db.scalars(select(Notification).where(Notification.template == "request.added")).all() == []
    )
    db.execute(
        update(Seller).where(Seller.id == uuid.UUID(bazaar.b_id)).values(bill_paused_at=None)
    )
    db.commit()
    assert bazaar.staff.post("/admin/product-requests/answer", json=body).status_code == 200


def test_a_number_among_the_words_is_not_kept_in_the_message(bazaar: Bazaar, db: DbSession) -> None:
    buyer, _ = bazaar.buyer()
    asked = _ask(buyer, "Baby cot 0911445566")
    body = {"request_id": asked, "seen_until": UNTIL, "answer": "not_yet"}
    assert bazaar.staff.post("/admin/product-requests/answer", json=body).status_code == 200
    retention.prune(db, datetime.now(UTC) + timedelta(days=91))
    db.commit()
    (told,) = db.scalars(select(Notification).where(Notification.template == "request.not_yet"))
    assert told.params["words"] == "Baby cot …"
    assert db.scalars(select(ProductRequest.query)).all() == ["Baby cot …"]
