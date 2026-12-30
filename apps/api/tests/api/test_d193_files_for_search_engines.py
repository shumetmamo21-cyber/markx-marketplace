"""D-193: the list of all public pages goes on in as many files as it needs."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session as DbSession

from markx.catalog import selectors
from tests.bazaar import Bazaar
from tests.conftest import ApiClient
from tests.factories import make_offer, make_product


def test_every_page_stands_in_one_file_and_none_is_left_out(
    db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    market = Bazaar(db)
    for number in range(5):
        product = make_product(
            market.staff, market.catalog, slug=f"phone-{number}", name_en=f"Phone {number}"
        )
        make_offer(market.a, market.a_id, product["variants"][0]["id"], price_santim=900_000)
    guest = ApiClient()

    def file(number: int) -> dict[str, list[str]]:
        answer = guest.get("/catalog/public-pages", params={"file": number})
        assert answer.status_code == 200, answer.text
        return dict(answer.json())

    whole = guest.get("/catalog/public-pages").json()
    assert whole == file(1)
    assert (whole["files"], len(whole["stores"]), len(whole["products"])) == (1, 2, 6)
    assert whole["products"][0] == "phone-4"
    # Two shops and six products in files of three: the shops first, the order is the same.
    monkeypatch.setattr(selectors, "PAGES_IN_A_FILE", 3)
    files = [file(number) for number in (1, 2, 3)]
    assert [one["files"] for one in files] == [3, 3, 3]
    assert [len(one["stores"]) + len(one["products"]) for one in files] == [3, 3, 2]
    for kind in ("categories", "stores", "products"):
        assert [slug for one in files for slug in one[kind]] == whole[kind]
    # And with a file that is full of shops.
    monkeypatch.setattr(selectors, "PAGES_IN_A_FILE", 2)
    files = [file(number) for number in range(1, 5)]
    assert [slug for one in files for slug in one["products"]] == whole["products"]
    past = file(9)
    assert (past["products"], past["stores"], past["categories"], past["files"]) == ([], [], [], 4)
