"""D-204: Telegram and Google Play have rules of their own for digital goods, so inside Telegram and
in the app none is for sale. On the site nothing changes. Every test here fails on the code before."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.search import service as search
from tests.api.test_d115_digital import Bought, _digital, _place, _quote, _upload
from tests.api.test_d132_paying_for_a_digital_item import say_where_buyers_pay
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import add_to_cart, image_bytes

SHELLS = ("in_tg", "shell")


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    made = Bazaar(db)
    say_where_buyers_pay(made.a, made.a_id)
    return made


def _for_sale(bazaar: Bazaar, db: DbSession) -> dict[str, Any]:
    listing = _digital(bazaar, "file")
    assert _upload(bazaar, listing["product_id"], image_bytes()).status_code == 200
    search.rebuild_all(db)
    db.commit()
    return listing


def _within(client: ApiClient, shell: str) -> ApiClient:
    client.http.cookies.set(f"markx_{shell}", "app")
    return client


def _seen(client: ApiClient, slug: str) -> dict[str, bool]:
    """Every list in which a buyer can come across it."""
    found = {
        "search": client.get("/search", params={"q": "sunrise entoto", "lang": "en"}),
        "without words": client.get("/search", params={"q": "", "lang": "en"}),
        "suggestions": client.get("/search/suggest", params={"q": "sunri", "lang": "en"}),
        "home": client.get("/search/home", params={"lang": "en"}),
        "shop": client.get("/catalog/stores/alpha/offers", params={"lang": "en"}),
    }
    for name, answer in found.items():
        assert answer.status_code == 200, (name, answer.text)
    return {name: slug in answer.text for name, answer in found.items()}


@pytest.mark.parametrize("shell", SHELLS)
def test_nothing_digital_is_shown_or_sold_there(bazaar: Bazaar, db: DbSession, shell: str) -> None:
    listing = _for_sale(bazaar, db)
    slug, offer = listing["slug"], listing["offer_id"]
    site = _seen(ApiClient(), slug)
    assert site["search"]
    assert site["without words"]
    assert site["shop"]
    inside = _within(ApiClient(), shell)
    assert not any(_seen(inside, slug).values())
    # Everything else is there as before.
    assert bazaar.product["slug"] in inside.get("/search", params={"q": "", "lang": "en"}).text
    # A link to it says what it is, and offers nothing.
    assert inside.get(f"/catalog/products/{slug}").status_code == 200
    assert inside.get(f"/catalog/products/{slug}/offers").json()["offers"] == []
    refused = inside.put(f"/cart/items/{offer}", json={"quantity": 1})
    assert (refused.status_code, error_code(refused)) == (409, "digital_not_here")
    # What was put into the cart on the site is not ordered there either.
    buyer, _ = bazaar.buyer()
    add_to_cart(buyer, offer)
    asked = _quote(_within(buyer, shell))
    assert (asked.status_code, error_code(asked)) == (409, "digital_not_here")
    buyer.http.cookies.delete(f"markx_{shell}")
    assert _place(buyer).status_code == 201


@pytest.mark.parametrize("shell", SHELLS)
def test_what_was_bought_on_the_site_can_be_used_and_is_not_paid_for_there(
    bazaar: Bazaar, db: DbSession, shell: str
) -> None:
    bought = Bought(bazaar, _for_sale(bazaar, db)["offer_id"])
    _within(bought.buyer, shell)
    said = bought.buyer.post(
        f"{bought.mine}/paid", json={"method": "telebirr", "reference": "ABC1234567"}
    )
    assert (said.status_code, error_code(said)) == (409, "digital_not_here")
    assert bought.pay().status_code == 200
    assert bought.link().status_code == 200


def test_what_is_the_same_for_everybody_is_asked_for_with_a_header(
    bazaar: Bazaar, db: DbSession
) -> None:
    slug = _for_sale(bazaar, db)["slug"]
    asked = {"params": {"q": "sunrise entoto", "lang": "en"}}
    assert slug in ApiClient().get("/search", **asked).text
    assert slug not in ApiClient().get("/search", headers={"X-MarkX-Shell": "app"}, **asked).text


def test_the_site_says_which_app_is_its_own(bazaar: Bazaar, db: DbSession) -> None:
    """Public, as Android reads it; changed only by a super administrator, and never to nonsense."""
    line = f"com.example.app {':'.join(f'{n:02X}' for n in range(32))}"
    assert ApiClient().get("/app-links").json() == {}
    wrong = bazaar.staff.put("/admin/settings/app.trusted", json={"value": "an app of mine"})
    assert (wrong.status_code, error_code(wrong)) == (422, "setting_invalid")
    done = bazaar.staff.put("/admin/settings/app.trusted", json={"value": line})
    assert done.status_code == 200, done.text
    assert ApiClient().get("/app-links").json() == {"com.example.app": [line.split(" ")[1]]}
