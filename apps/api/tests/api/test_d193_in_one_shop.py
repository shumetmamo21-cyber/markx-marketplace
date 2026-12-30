"""D-193: a buyer searches inside one shop with the same words and filters as in all of MarkX, and reads
that shop's own prices.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession

from markx.search.models import SearchQuery
from markx.worker.runner import run_once
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import make_offer, make_product


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    """Both shops sell the same telephone, Beta for less; Alpha alone sells another, and a used one."""
    market = Bazaar(db)
    case = make_product(
        market.staff, market.catalog, slug="blue-case", name_en="Blue telephone case",
        name_am="ሰማያዊ የስልክ ሽፋን",
    )  # fmt: skip
    make_offer(market.a, market.a_id, case["variants"][0]["id"], price_santim=50_000, quantity=0)
    run_once(datetime.now(UTC))
    return market


def _in(shop: str | None, q: str = "", **asked: Any) -> dict[str, Any]:
    params = {"q": q, "lang": "en", **({"store": shop} if shop else {}), **asked}
    answer = ApiClient().get("/search", params=params)
    assert answer.status_code == 200, answer.text
    return dict(answer.json())


def test_only_that_shops_goods_at_its_own_prices(bazaar: Bazaar) -> None:
    everywhere, alpha, beta = (_in(shop, "galaxy") for shop in (None, "alpha", "beta"))
    assert [one["results"][0]["min_price_santim"] for one in (everywhere, alpha, beta)] == [
        1_790_000, 1_850_000, 1_790_000,
    ]  # fmt: skip
    for one, name in ((alpha, "alpha"), (beta, "beta")):
        assert one["total"] == 1
        assert [fact["store_slug"] for fact in one["on_cards"]] == [name]
    assert (alpha["store_name"], everywhere["store_name"]) == ("Alpha", None)
    # Also what is sold out there, as on the shop's own page, and never what another one sells.
    assert _in("alpha")["total"] == 2
    (case,) = _in("alpha", "case")["results"]
    assert (case["slug"], case["in_stock"]) == ("blue-case", False)
    assert _in("beta", "case")["total"] == 0
    assert _in("beta")["total"] == 1


def test_the_words_the_filters_and_the_order_are_those_of_all_of_markx(bazaar: Bazaar) -> None:
    assert _in("alpha", "ሽፋን", lang="am")["results"][0]["slug"] == "blue-case"
    assert _in("alpha", in_stock=True)["total"] == 1
    assert _in("alpha", max_price=1_800_000)["total"] == 0
    assert _in("beta", max_price=1_800_000)["total"] == 1
    assert _in("alpha", condition="used")["total"] == 0
    assert _in("alpha", category="phones")["total"] == 2
    for sort in ("price", "newest", "freshness"):
        assert _in("alpha", sort=sort)["results"][0]["min_price_santim"] == 1_850_000
    # Brought to the buyer's place: Alpha's rider brings it, Beta hands over at its counter.
    there = _in("alpha", "galaxy", zone="bole", sort="total")
    assert there["delivered"][0]["total_santim"] == 1_850_000 + 15_000
    assert _in("beta", "galaxy", zone="bole")["delivered"] == []
    page = _in("alpha", limit=1, offset=1)
    assert (page["total"], len(page["results"])) == (2, 1)


def test_what_a_shop_does_not_have_is_no_gap_of_markx(bazaar: Bazaar, db: DbSession) -> None:
    asked = select(func.count()).select_from(SearchQuery)
    before = db.scalar(asked)
    nothing = _in("beta", "washing machine")
    # Nothing of other shops stands in its place.
    assert (nothing["total"], nothing["near"], nothing["did_you_mean"]) == (0, [], [])
    db.rollback()
    assert db.scalar(asked) == before
    _in(None, "washing machine")
    db.rollback()
    assert db.scalar(asked) == (before or 0) + 1


def test_a_shop_without_a_page_has_no_search(bazaar: Bazaar) -> None:
    for slug in ("nobody", "alpha"):
        if slug == "alpha":
            closed = bazaar.staff.post(
                f"/admin/sellers/{bazaar.a_id}/suspend", json={"reason": "a test of the search"}
            )
            assert closed.status_code == 200, closed.text
        answer = ApiClient().get("/search", params={"store": slug})
        assert (answer.status_code, error_code(answer)) == (404, "store_not_found")
