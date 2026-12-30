"""Ways that nobody had walked to their end (D-195).

* A shop that suggests a product hears what MarkX decided, with the reason; one that writes only Amharic
  can suggest.
* The yearly check of a shop (blueprint D.3, AD-01) waits on the staff's first page once it is due.

Every test here fails on the code before D-195.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session as DbSession

from markx.notifications import texts
from markx.notifications.models import Notification
from markx.ops import waiting
from markx.sellers.models import Seller
from markx.telegram_bot import keyboards
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import propose_product, render_product_pictures


def _suggest(bazaar: Bazaar, name_am: str, name_en: str) -> Any:
    body = {
        "category_id": bazaar.product["category_id"], "name_am": name_am, "name_en": name_en,
        "specs": {}, "variants": [],
    }  # fmt: skip
    sent = propose_product(bazaar.a, bazaar.a_id, body)
    if sent.status_code == 201:
        render_product_pictures(sent.json()["id"])
    return sent


def _heard(db: DbSession, client: ApiClient) -> list[tuple[str, dict[str, Any]]]:
    db.rollback()
    me = uuid.UUID(client.get("/me").json()["id"])
    return [
        (row.template, row.params)
        for row in db.scalars(
            select(Notification)
            .where(Notification.user_id == me, Notification.template.like("seller.product_%"))
            .order_by(Notification.created_at)
        )
    ]


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


@pytest.fixture
def plain(bazaar: Bazaar) -> Bazaar:
    """A category without details that must be filled in."""
    made = bazaar.staff.post(
        "/admin/catalog/categories",
        json={"slug": "baskets", "name_am": "ቅርጫቶች", "name_en": "Baskets"},
    )
    assert made.status_code == 201, made.text
    bazaar.product["category_id"] = made.json()["id"]
    return bazaar


def test_a_shop_hears_what_became_of_its_suggestion(plain: Bazaar, db: DbSession) -> None:
    yes = _suggest(plain, "የሐረር ቅርጫት", "Harar basket").json()
    no = _suggest(plain, "ቅርጫት", "Basket").json()
    twice = _suggest(plain, "የሐረር ሞሰብ", "Harari basket").json()
    assert _heard(db, plain.a) == []
    staff = plain.staff
    assert staff.post(f"/admin/catalog/products/{yes['id']}/approve").status_code == 200
    why = "The photo shows another thing."
    assert staff.post(
        f"/admin/catalog/products/{no['id']}/archive", json={"note": why}
    ).status_code == 200  # fmt: skip
    assert staff.post(
        f"/admin/catalog/products/{twice['id']}/merge", json={"into_product_id": yes["id"]}
    ).status_code == 200  # fmt: skip
    shop = {"seller_id": plain.a_id}
    assert _heard(db, plain.a) == [
        ("seller.product_added", {**shop, "product_am": "የሐረር ቅርጫት", "product_en": "Harar basket",
                                  "product_slug": "harar-basket"}),
        ("seller.product_declined", {**shop, "product_am": "ቅርጫት", "product_en": "Basket",
                                     "note": why}),
        ("seller.product_merged", {**shop, "product_am": "የሐረር ሞሰብ",
                                   "product_en": "Harari basket", "product_slug": "harar-basket"}),
    ]  # fmt: skip
    # Nobody else hears of it, and a product that is taken out later is no suggestion any more.
    assert _heard(db, plain.b) == []
    staff.post(f"/admin/catalog/products/{yes['id']}/archive", json={"note": why})
    assert len(_heard(db, plain.a)) == 3


@pytest.mark.parametrize("language", ["en", "am"])
def test_telegram_says_it_too_with_the_way_to_the_price(language: str) -> None:
    seller = uuid.uuid4()
    params = {"seller_id": str(seller), "product_slug": "harar-basket", "note": "secret why"}
    for template in ("seller.product_added", "seller.product_merged", "seller.product_declined"):
        said = texts.render_telegram(template, params, language)
        assert said != texts.GENERIC_TEXT[language]
        assert "secret why" not in said
        (((button,),),) = [
            keyboards.for_notification(template, params, language)["inline_keyboard"]
        ]  # type: ignore[index]
        assert ("harar-basket" in button["url"]) is (template != "seller.product_declined")


def test_a_shop_that_writes_only_amharic_can_suggest_a_product(plain: Bazaar) -> None:
    sent = _suggest(plain, "ነጭ ሽንኩርት", "ነጭ ሽንኩርት")
    assert sent.status_code == 201, sent.text
    assert sent.json()["slug"].startswith("nech-")
    # The same name once more gets another address, and a name without a sound one that MarkX makes.
    assert _suggest(plain, "ነጭ ሽንኩርት", "ነጭ ሽንኩርት").status_code in (201, 409)
    assert _suggest(plain, "፳፰", "28").status_code == 201
    # A link name that staff type themselves is still theirs to choose.
    own = plain.staff.post(
        "/admin/catalog/products",
        json={"category_id": plain.product["category_id"], "name_am": "ሀ", "name_en": "ሀ",
              "slug": "ነጭ", "specs": {}, "variants": []},
    )  # fmt: skip
    assert own.status_code == 422, error_code(own)


def test_the_yearly_check_waits_on_the_first_page_from_its_day(
    bazaar: Bazaar, db: DbSession
) -> None:
    admin = uuid.UUID(bazaar.staff.get("/me").json()["id"])
    now = datetime.now(UTC)

    def waits(at: datetime) -> list[waiting.Waiting]:
        db.rollback()
        return [
            one for one in waiting.what_waits(db, at, user_id=admin, role="super_admin")
            if one.key == "yearly_checks"
        ]  # fmt: skip

    assert waits(now) == []
    day = db.scalar(select(Seller.recheck_due_on).where(Seller.id == uuid.UUID(bazaar.a_id)))
    assert day is not None
    assert waits(now + timedelta(days=363)) == []
    (one,) = waits(now + timedelta(days=366))
    assert (one.path, one.count, one.since) == ("sellers?show=check", 2, day)
    # A closed shop needs none, and one that was checked waits for the next year.
    db.execute(update(Seller).values(recheck_due_on=date.today() - timedelta(days=1)))
    db.commit()
    assert bazaar.b.post(f"/seller/{bazaar.b_id}/close").status_code == 200
    assert [w.count for w in waits(now)] == [1]
    done = bazaar.staff.post(
        f"/admin/sellers/{bazaar.a_id}/recheck", json={"reason": "Licence renewed"}
    )
    assert done.status_code == 200
    assert waits(now) == []
