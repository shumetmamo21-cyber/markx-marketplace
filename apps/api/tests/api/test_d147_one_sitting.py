"""A shop puts up its products in one sitting (D-147).

One language is enough, Amharic or English; a name without Latin letters gets a short
address that MarkX makes; and a shop that was just approved sees its first steps. Every
test here fails on the code before D-147.
"""

from __future__ import annotations

import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import Engine, func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.accounts.models import User
from markx.catalog.models import Product
from markx.core.ethiopic import written_in
from markx.core.slugs import made_slug
from markx.offers.models import Offer
from markx.sellers import first_steps
from markx.sellers.models import Seller, SellerMember, Store
from markx.worker.runner import run_once
from tests.api.test_d114_listings import _seed
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import (
    create_listing,
    image_bytes,
    listing_body,
    make_listing,
    make_seller,
    say_deliveries,
)

NAME = "በእጅ የተሸመነ ጋቢ"
WORDS = "ሞቅ ያለ የጥጥ ጋቢ፣ በእጅ የተሸመነ።"


def amharic(category_id: str, **more: Any) -> dict[str, Any]:
    """What the form sends for a shop that writes Amharic only."""
    return listing_body(
        category_id,
        **{"title_en": None, "description_en": None, "title_am": NAME, "description_am": WORDS}
        | more,
    )


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def _words(listing: dict[str, Any]) -> tuple[str, str, str, str]:
    return (
        listing["title_en"], listing["title_am"],
        listing["description_en"], listing["description_am"],
    )  # fmt: skip


# == one language is enough =====================================================================


def test_amharic_alone_is_enough_and_the_address_is_short_and_made_by_markx(
    bazaar: Bazaar, db: DbSession
) -> None:
    category = bazaar.catalog["electronics"]
    made = create_listing(bazaar.a, bazaar.a_id, amharic(category))
    assert made.status_code == 201, made.text
    listing = made.json()
    assert _words(listing) == (NAME, NAME, WORDS, WORDS)
    assert re.fullmatch(r"p-[a-z0-9]{7}", listing["slug"])
    # Another with the same name has an address of its own.
    again = create_listing(bazaar.a, bazaar.a_id, amharic(category)).json()
    assert re.fullmatch(r"p-[a-z0-9]{7}", again["slug"])
    assert again["slug"] != listing["slug"]
    # A number alone says nothing: the address is a made one too.
    number = create_listing(bazaar.a, bazaar.a_id, amharic(category, title_am="ጫማ 38")).json()
    assert number["slug"].startswith("p-")
    # Latin letters in the name are the address, as ever.
    mixed = create_listing(bazaar.a, bazaar.a_id, amharic(category, title_am="ቴክኖ Spark 20"))
    assert mixed.json()["slug"] == "spark-20"


def test_buyers_read_and_find_it_in_both_languages(bazaar: Bazaar) -> None:
    listing = make_listing(
        bazaar.a, bazaar.a_id, bazaar.catalog["electronics"], title_en=None, title_am=NAME,
        description_en=None, description_am=WORDS,
    )  # fmt: skip
    run_once(datetime.now(UTC), jobs=())
    buyer = ApiClient()
    for lang in ("am", "en"):
        page = buyer.get(f"/catalog/products/{listing['slug']}", params={"lang": lang})
        assert page.status_code == 200, page.text
        assert (page.json()["name"], page.json()["description"]) == (NAME, WORDS)
        for words in (NAME, "ጋቢ", "የተሸመነ"):
            found = buyer.get("/search", params={"q": words, "lang": lang}).json()["results"]
            assert listing["slug"] in [one["slug"] for one in found], (lang, words)


def test_something_must_be_said_in_one_of_them(bazaar: Bazaar, db: DbSession) -> None:
    category = bazaar.catalog["electronics"]
    before = db.scalar(select(func.count()).select_from(Product))
    db.rollback()
    for wrong in (
        {"title_am": None}, {"title_am": "  "}, {"title_am": "ጋ"}, {"description_am": None},
        {"description_am": " "}, {"title_en": "", "title_am": ""},
    ):  # fmt: skip
        refused = create_listing(bazaar.a, bazaar.a_id, amharic(category, **wrong))
        assert (refused.status_code, error_code(refused)) == (422, "validation_failed"), wrong
    assert db.scalar(select(func.count()).select_from(Product)) == before
    # A name in one language and the words about it in the other are both there.
    each = create_listing(
        bazaar.a, bazaar.a_id,
        amharic(category, title_en="Cotton gabi", title_am=None),
    )  # fmt: skip
    assert _words(each.json()) == ("Cotton gabi", "Cotton gabi", WORDS, WORDS)
    assert each.json()["slug"] == "cotton-gabi"


def test_what_may_never_be_sold_is_refused_in_the_one_language_given(
    bazaar: Bazaar, migrator_engine: Engine
) -> None:
    _seed(migrator_engine)
    category = bazaar.catalog["electronics"]
    for given in (
        {"title_am": "ሽጉጥ ለሽያጭ"}, {"description_am": "አዲስ ሽጉጥ"},
        {"title_am": None, "title_en": "Pistol, almost new"}, {"description_en": "a pistol"},
    ):  # fmt: skip
        refused = create_listing(bazaar.a, bazaar.a_id, amharic(category, **given))
        assert error_code(refused) == "restricted_goods", given
    listing = create_listing(bazaar.a, bazaar.a_id, amharic(category)).json()
    path = f"/seller/{bazaar.a_id}/listings/{listing['product_id']}"
    for change in ({"title_am": "ሽጉጥ"}, {"description_en": "a pistol"}):
        assert error_code(bazaar.a.patch(path, json=change)) == "restricted_goods"


def test_correcting_it_later_follows_the_same_rule(bazaar: Bazaar) -> None:
    listing = create_listing(bazaar.a, bazaar.a_id, amharic(bazaar.catalog["electronics"])).json()
    slug, path = listing["slug"], f"/seller/{bazaar.a_id}/listings/{listing['product_id']}"

    def change(**words: str | None) -> tuple[str, str, str, str]:
        changed = bazaar.a.patch(path, json=words)
        assert changed.status_code == 200, changed.text
        assert changed.json()["slug"] == slug  # never another address
        return _words(changed.json())

    # The words that were given are corrected, and what buyers read in English follows.
    assert change(title_am="ነጭ ጋቢ") == ("ነጭ ጋቢ", "ነጭ ጋቢ", WORDS, WORDS)
    # The other language is added, corrected and taken away again.
    assert change(title_en="White gabi") == ("White gabi", "ነጭ ጋቢ", WORDS, WORDS)
    assert change(title_am="ጥቁር ጋቢ") == ("White gabi", "ጥቁር ጋቢ", WORDS, WORDS)
    assert change(title_en="") == ("ጥቁር ጋቢ", "ጥቁር ጋቢ", WORDS, WORDS)
    assert change(title_en="Black gabi", title_am=None) == (
        "Black gabi", "Black gabi", WORDS, WORDS,
    )  # fmt: skip
    # English was the one given now, and its copy follows it.
    assert change(title_en="Blue gabi") == ("Blue gabi", "Blue gabi", WORDS, WORDS)
    # A name in Latin letters, written on the Amharic page, is corrected as one text too: no
    # old name is left for whoever reads English.
    assert change(title_am="Samsung A15", title_en="")[:2] == ("Samsung A15", "Samsung A15")
    assert change(title_am="Samsung A25")[:2] == ("Samsung A25", "Samsung A25")
    assert change(title_en="ነጭ ጋቢ", title_am=None)[:2] == ("ነጭ ጋቢ", "ነጭ ጋቢ")
    assert change(title_en="ጥቁር ጋቢ")[:2] == ("ጥቁር ጋቢ", "ጥቁር ጋቢ")
    assert change(title_am="", title_en="Blue gabi")[:2] == ("Blue gabi", "Blue gabi")
    # An Amharic name corrected to one in Latin letters, on the Amharic page, is no English
    # translation; English added to an Amharic name is one.
    assert change(title_am="ሳምሰንግ ስልክ A15", title_en="")[:2] == ("ሳምሰንግ ስልክ A15",) * 2
    assert change(title_am="Samsung Galaxy A25")[:2] == ("Samsung Galaxy A25",) * 2
    assert change(title_am="ስልክ Samsung A15", title_en="")[:2] == ("ስልክ Samsung A15",) * 2
    assert change(title_am="ስልክ ሳምሰንግ A25")[:2] == ("ስልክ ሳምሰንግ A25",) * 2
    assert change(title_en="Samsung phone A25")[:2] == ("Samsung phone A25", "ስልክ ሳምሰንግ A25")
    assert change(title_am="", title_en="Blue gabi")[:2] == ("Blue gabi", "Blue gabi")
    for nothing, code in (
        ({"title_en": ""}, "title_required"), ({"title_en": "", "title_am": ""}, "title_required"),
        ({"description_am": ""}, "description_required"),
    ):  # fmt: skip
        assert error_code(bazaar.a.patch(path, json=nothing)) == code
    assert _words(bazaar.a.get(path).json())[0] == "Blue gabi"


def test_the_language_of_words_is_that_of_most_of_their_letters() -> None:
    for words, language in (
        (NAME, "am"), ("Cotton gabi", "en"), ("ስልክ Samsung A15", "en"),
        ("አዲስ ሳምሰንግ ስልክ Galaxy A15", "am"), ("Habesha kemis (ሐበሻ ቀሚስ)", "en"),
        ("38", "en"), ("", "en"),
    ):  # fmt: skip
        assert written_in(words) == language, words
    assert len({made_slug() for _ in range(500)}) == 500


# == what is sent twice arrives once ============================================================

KEY, OTHER_KEY = "form-0123456789abcdef", "form-fedcba9876543210"


def _send(client: ApiClient, seller_id: str, body: dict[str, Any], key: str | None) -> Any:
    return client.post(
        f"/seller/{seller_id}/listings",
        params={"lang": "en"},
        data={"listing": json.dumps(body)} | ({"idempotency_key": key} if key else {}),
        files=[("photos", ("photo.png", image_bytes(), "image/png"))],
    )


def _products(db: DbSession) -> int:
    db.rollback()
    return db.scalar(
        select(func.count()).select_from(Product).where(Product.owner_seller_id.is_not(None))
    ) or 0  # fmt: skip


def test_a_product_sent_again_from_the_same_form_is_there_once(
    bazaar: Bazaar, db: DbSession
) -> None:
    body = amharic(bazaar.catalog["electronics"])
    first = _send(bazaar.a, bazaar.a_id, body, KEY)
    assert first.status_code == 201, first.text
    # Whatever was changed before "Try again", and though the hour is full: it has arrived, and
    # the answer says how.
    ratelimit_key = f"listing-create:{bazaar.a_id}"
    db.execute(text("update rate_limit_counters set count = 60 where bucket = :b"),
               {"b": ratelimit_key})  # fmt: skip
    db.commit()
    for again in (body, body | {"price_santim": 1_00}, body | {"title_am": "ሌላ"}):
        answer = _send(bazaar.a, bazaar.a_id, again, KEY)
        assert (answer.status_code, answer.json()["product_id"]) == (
            200, first.json()["product_id"],
        )  # fmt: skip
        assert (answer.json()["price_santim"], answer.json()["title_am"]) == (250_000, NAME)
    assert _products(db) == 1
    assert error_code(_send(bazaar.a, bazaar.a_id, body, OTHER_KEY)) == "rate_limited"
    # The key is that shop's own; so is the next form's.
    assert _send(bazaar.b, bazaar.b_id, body, KEY).status_code == 201
    db.execute(text("delete from rate_limit_counters"))
    db.commit()
    assert _send(bazaar.a, bazaar.a_id, body, OTHER_KEY).status_code == 201
    # From a page without one: as before.
    for _ in range(2):
        assert _send(bazaar.a, bazaar.a_id, body, None).status_code == 201
    assert _products(db) == 5
    assert _send(bazaar.a, bazaar.a_id, body, "short").status_code == 422


def test_two_at_the_same_moment_are_one_and_a_page_can_ask_whether_it_arrived(
    bazaar: Bazaar, db: DbSession
) -> None:
    body = amharic(bazaar.catalog["electronics"])
    path = f"/seller/{bazaar.a_id}/listings"
    assert bazaar.a.get(path, params={"idempotency_key": KEY}).json() == []
    with ThreadPoolExecutor(2) as pool:
        both = list(pool.map(lambda _: _send(bazaar.a, bazaar.a_id, body, KEY), range(2)))
    assert sorted(one.status_code for one in both) == [200, 201]
    assert len({one.json()["product_id"] for one in both}) == 1
    assert _products(db) == 1
    create_listing(bazaar.a, bazaar.a_id, body)
    (found,) = bazaar.a.get(path, params={"idempotency_key": KEY}).json()
    assert found["product_id"] == both[0].json()["product_id"]
    assert bazaar.b.get(
        f"/seller/{bazaar.b_id}/listings", params={"idempotency_key": KEY}
    ).json() == []  # fmt: skip


# == the first steps ============================================================================


@pytest.fixture
def telegram(monkeypatch: pytest.MonkeyPatch) -> None:
    """A server on which Telegram can be connected."""
    monkeypatch.setattr(first_steps, "linking_available", lambda: True)


def _steps(client: ApiClient, seller_id: str) -> dict[str, bool]:
    response = client.get(f"/seller/{seller_id}/first-steps")
    assert response.status_code == 200, response.text
    return {step["key"]: step["done"] for step in response.json()}


def test_each_first_step_is_ticked_by_itself_and_the_box_goes_when_all_are_done(
    bazaar: Bazaar, db: DbSession, telegram: None
) -> None:
    shop, shop_id = make_seller(bazaar.staff, "0911000071", tin="0000000071", trade_name="New shop")
    todo = {
        "product": False, "shop": False, "hours": False, "delivery": False, "telegram": False,
        "sign": False,
    }  # fmt: skip
    assert _steps(shop, shop_id) == todo
    # A product: also one still waiting for its photo to be made ready.
    listing = create_listing(shop, shop_id, amharic(bazaar.catalog["electronics"]))
    assert listing.status_code == 201, listing.text
    assert _steps(shop, shop_id) == todo | {"product": True}
    # Its hours in words of its own are no hours that count, and no picture (D-171).
    hours = shop.patch(f"/seller/{shop_id}/store", json={"working_hours": "Mon to Sat, 9 to 18"})
    assert hours.status_code == 200, hours.text
    assert _steps(shop, shop_id) == todo | {"product": True}
    logo = shop.post(
        f"/seller/{shop_id}/store/logo", files={"file": ("l.png", image_bytes(), "image/png")}
    )
    assert logo.status_code == 200, logo.text
    assert _steps(shop, shop_id) == todo | {"product": True, "shop": True}
    day = {"open": "09:00", "close": "18:00"}
    said = shop.put(f"/seller/{shop_id}/hours", json={"week": [day] * 6 + [None]})
    assert said.status_code == 200, said.text
    assert _steps(shop, shop_id) == todo | {"product": True, "shop": True, "hours": True}
    # Where it sends, also in Addis Ababa (D-182).
    say_deliveries(shop, shop_id, own=("seller_rider", 100, 1))
    assert _steps(shop, shop_id) == dict.fromkeys(todo, True) | {"telegram": False, "sign": False}
    # Somebody who answers its orders has Telegram; not only whoever reads the page.
    helper, _ = bazaar.buyer()
    who = uuid.UUID(helper.get("/me").json()["id"])
    db.execute(
        update(User).where(User.id == who)
        .values(telegram_id=7147, bound_telegram_id=7147, telegram_linked_at=datetime.now(UTC))
    )  # fmt: skip
    member = SellerMember(seller_id=uuid.UUID(shop_id), user_id=who, role="finance")
    db.add(member)
    db.commit()
    assert _steps(shop, shop_id)["telegram"] is False  # this one answers no orders
    member.role = "manager"
    db.commit()
    assert _steps(shop, shop_id)["telegram"] is True
    # The sign: the last one, and the box goes.
    assert _steps(shop, shop_id)["sign"] is False
    noted = shop.post(f"/seller/{shop_id}/first-steps", json={"what": "sign_taken"})
    assert (noted.status_code, noted.json()) == (200, [])
    assert _steps(shop, shop_id) == {}


def test_the_shop_closes_the_box_itself_and_only_its_own(bazaar: Bazaar, db: DbSession) -> None:
    # Where a server has no Telegram there is nothing to connect.
    assert set(_steps(bazaar.a, bazaar.a_id)) == {"product", "shop", "hours", "delivery", "sign"}
    path = f"/seller/{bazaar.a_id}/first-steps"
    assert bazaar.b.post(path, json={"what": "closed"}).status_code in (403, 404)
    assert bazaar.b.get(path).status_code in (403, 404)
    assert bazaar.a.post(path, json={"what": "everything"}).status_code == 422
    for _ in range(2):
        closed = bazaar.a.post(path, json={"what": "closed"})
        assert (closed.status_code, closed.json()) == (200, [])
    assert _steps(bazaar.a, bazaar.a_id) == {}
    assert _steps(bazaar.b, bazaar.b_id) != {}
    # A shop that may not sell has other things to do first.
    db.execute(update(Store).values(first_steps_closed_at=None))
    db.execute(
        update(Seller).where(Seller.id == uuid.UUID(bazaar.a_id))
        .values(status="suspended", suspended_at=func.now())
    )  # fmt: skip
    db.commit()
    assert _steps(bazaar.a, bazaar.a_id) == {}
    assert db.scalar(select(func.count()).select_from(Offer)) != 0
