"""The picture of a link that somebody sends, and the list of all public pages (D-141).

Every test here fails on the code before D-141.
"""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from PIL import Image
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from markx.catalog import selectors
from markx.catalog.models import Category, Product
from markx.core.storage import StoredFileMissing, get_public_storage
from markx.images import cards
from markx.offers.models import Offer
from markx.sellers.models import Seller, Store
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import image_bytes


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _picture(answer: Any) -> Image.Image:
    assert answer.status_code == 200, answer.text
    assert answer.headers["content-type"] == "image/jpeg"
    # As long as the photo itself may be remembered (D-137).
    assert answer.headers["cache-control"] == "public, max-age=86400"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["x-robots-tag"] == "noindex"
    picture = Image.open(io.BytesIO(answer.content))
    assert (picture.format, picture.size) == ("JPEG", (cards.WIDTH, cards.HEIGHT))
    return picture


def test_a_products_first_photo_whole_on_white_and_none_when_buyers_do_not_see_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    slug = bazaar.product["slug"]
    path = f"/cards/products/{slug}.jpg"
    guest = ApiClient()
    picture = _picture(guest.get(path))
    assert picture.getpixel((3, 3)) == (255, 255, 255)
    assert picture.getpixel((cards.WIDTH // 2, cards.HEIGHT // 2)) != (255, 255, 255)
    product = update(Product).where(Product.slug == slug)
    for status in ("archived", "draft"):
        db.execute(product.values(status=status))
        db.commit()
        gone = guest.get(path)
        assert (gone.status_code, error_code(gone)) == (404, "card_not_found"), status
    db.execute(product.values(status="approved"))
    db.commit()
    assert guest.get(path).status_code == 200
    for odd in ("no-such-product", "../../etc/passwd", "A", "a" * 200, "%00"):
        assert guest.get(f"/cards/products/{odd}.jpg").status_code in (404, 422), odd


def test_a_shops_own_listing_has_a_card_only_while_buyers_see_it(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Its shop suspended or closed, or taken down by staff: the picture is gone and so
    is its place in the list of public pages, although the listing is still approved."""
    slug = bazaar.product["slug"]
    seller = uuid.UUID(bazaar.a_id)
    product = update(Product).where(Product.slug == slug)
    db.execute(product.values(owner_seller_id=seller))
    db.commit()
    guest = ApiClient()

    def seen() -> tuple[int, bool]:
        listed = guest.get("/catalog/public-pages").json()["products"]
        return guest.get(f"/cards/products/{slug}.jpg").status_code, slug in listed

    assert seen() == (200, True)
    for status in ("suspended", "closed"):
        db.execute(update(Seller).where(Seller.id == seller).values(status=status))
        db.commit()
        assert seen() == (404, False), status
    db.execute(update(Seller).where(Seller.id == seller).values(status="active"))
    db.commit()
    assert seen() == (200, True)
    db.execute(update(Offer).values(status="removed", removed_by_staff_at=datetime.now(UTC)))
    db.commit()
    assert seen() == (404, False)


def test_a_card_whose_file_is_damaged_is_not_found(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    for content in (b"", b"no picture", image_bytes(size=(300, 300))[:200]):
        monkeypatch.setattr(type(get_public_storage()), "get", lambda self, key, kept=content: kept)
        answer = ApiClient().get(f"/cards/products/{bazaar.product['slug']}.jpg")
        assert (answer.status_code, error_code(answer)) == (404, "card_not_found")


def test_a_card_whose_file_is_gone_is_not_found(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    def missing(self: Any, key: str) -> bytes:
        raise StoredFileMissing(key)

    monkeypatch.setattr(type(get_public_storage()), "get", missing)
    assert ApiClient().get(f"/cards/products/{bazaar.product['slug']}.jpg").status_code == 404


def test_a_shops_picture_while_it_trades_and_has_one(bazaar: Bazaar, db: DbSession) -> None:
    slug = db.scalars(select(Store.slug).where(Store.seller_id == uuid.UUID(bazaar.a_id))).one()
    path = f"/cards/stores/{slug}.jpg"
    guest = ApiClient()
    assert guest.get(path).status_code == 404  # it has none
    sent = bazaar.a.post(
        f"/seller/{bazaar.a_id}/store/logo",
        files={"file": ("l.png", image_bytes(size=(300, 300)), "image/png")},
    )
    assert sent.status_code == 200, sent.text
    picture = _picture(guest.get(path))
    side = cards.LOGO_SIDE // 2
    middle = (cards.WIDTH // 2, cards.HEIGHT // 2)
    assert picture.getpixel((middle[0] - side - 24, middle[1])) == (255, 255, 255)
    assert picture.getpixel(middle) != (255, 255, 255)
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id)).values(status="suspended"))
    db.commit()
    assert guest.get(path).status_code == 404


def test_a_picture_of_any_shape_stands_whole_on_the_card() -> None:
    for size in ((1200, 300), (300, 1200), (20, 20), (1, 900)):
        out = io.BytesIO()
        Image.new("RGBA", size, (10, 90, 60, 255)).save(out, "PNG")
        card = Image.open(io.BytesIO(cards.draw(out.getvalue())))
        assert card.size == (1200, 630)
        for corner in ((0, 0), (1199, 0), (0, 629), (1199, 629)):
            assert card.getpixel(corner) == (255, 255, 255), size
    # What can be seen through is white, never black.
    out = io.BytesIO()
    Image.new("RGBA", (50, 50), (0, 0, 0, 0)).save(out, "PNG")
    assert Image.open(io.BytesIO(cards.draw(out.getvalue()))).getpixel((600, 315)) == (255,) * 3


@pytest.mark.usefixtures("frozen_minute")
def test_nobody_keeps_the_server_drawing(bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("markx.images.router.CARDS_PER_MINUTE", 2)
    guest = ApiClient(ip="198.51.100.141")
    logo = "/cards/stores/no-such-shop.jpg"
    path = f"/cards/products/{bazaar.product['slug']}.jpg"
    assert [guest.get(path).status_code for _ in range(3)] == [200, 200, 429]
    assert guest.get(logo).status_code == 429


def test_the_list_of_public_pages_names_what_everybody_may_open(
    bazaar: Bazaar, db: DbSession
) -> None:
    guest = ApiClient()
    slug = bazaar.product["slug"]
    listed = guest.get("/catalog/public-pages").json()
    stores = set(db.scalars(select(Store.slug)))
    assert (listed["products"], set(listed["stores"])) == ([slug], stores)
    assert "phones" in listed["categories"]
    # And in how many files all of them stand (D-193): in one as long as they fit.
    assert set(listed) == {"products", "stores", "categories", "files"}
    assert listed["files"] == 1
    db.execute(update(Product).where(Product.slug == slug).values(status="archived"))
    db.execute(update(Category).where(Category.slug == "phones").values(is_active=False))
    db.execute(update(Seller).where(Seller.id == uuid.UUID(bazaar.b_id)).values(status="closed"))
    db.commit()
    listed = guest.get("/catalog/public-pages").json()
    assert listed["products"] == []
    assert "phones" not in listed["categories"]
    assert len(listed["stores"]) == len(stores) - 1
    assert 2 * selectors.PAGES_IN_A_FILE < 49_000
