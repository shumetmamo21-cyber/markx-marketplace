"""The home page is products from its first line to its last (D-179).

`GET /search/home`: popular, newly added and best prices, then all the other products. While few
can be ordered there is one group with all of them; no product stands twice; no row but the last
one ends in a hole; and "Show more" goes on where the page stopped.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session as DbSession

from markx.core import settings_store
from markx.offers.models import Inventory, Offer
from markx.search import service as search
from markx.search.models import SearchDocument, SearchQuery
from markx.sellers.models import Seller
from tests import market
from tests.conftest import ApiClient, error_code

ROWS = ("popular", "newest", "best_prices")


def _open(db: DbSession, how_many: int) -> None:
    market.open_market(db, market.goods()[:how_many])


def _home(**asked: Any) -> dict[str, Any]:
    response = ApiClient().get("/search/home", params={"lang": "en", **asked})
    assert response.status_code == 200, response.text
    return dict(response.json())


def _shown(page: dict[str, Any]) -> list[str]:
    return [card["slug"] for name in (*ROWS, "others") for card in page[name]]


def _again(db: DbSession) -> None:
    db.commit()
    search.rebuild_all(db)
    db.commit()


@pytest.mark.parametrize("how_many", [1, 11, 35])
def test_with_few_products_there_is_one_group_with_all_of_them(
    db: DbSession, how_many: int
) -> None:
    _open(db, how_many)
    page = _home()
    assert [page[name] for name in ROWS] == [[], [], []]
    # All at once: nobody has to press "Show more" for the eleventh of eleven.
    assert len(page["others"]) == page["others_total"] == how_many
    assert len(set(_shown(page))) == how_many
    # Each card's price and shop, once.
    assert [fact["product_id"] for fact in page["on_cards"]] == [
        card["product_id"] for card in page["others"]
    ]


def test_from_36_on_there_are_three_full_rows_and_nothing_twice(db: DbSession) -> None:
    _open(db, 36)
    page = _home()
    assert [len(page[name]) for name in ROWS] == [12, 12, 12]
    # The three rows hold everything: nothing is left, and no heading stands over nothing.
    assert (page["others"], page["others_total"]) == ([], 0)
    assert len(set(_shown(page))) == 36


def test_show_more_goes_on_to_the_last_product_and_repeats_none(db: DbSession) -> None:
    _open(db, 100)
    first = _home()
    assert [len(first[name]) for name in ROWS] == [12, 12, 12]
    assert (len(first["others"]), first["others_total"]) == (24, 64)
    more = _home(others=48)
    assert _shown(more)[: len(_shown(first))] == _shown(first)
    whole = _home(others=72)
    assert len(whole["others"]) == 64
    assert len(_shown(whole)) == len(set(_shown(whole))) == 100
    assert len(whole["on_cards"]) == 100


def test_a_row_that_cannot_be_filled_is_left_out_and_its_goods_stand_below(db: DbSession) -> None:
    """Best prices are prices that were confirmed lately. When fewer than twelve were, the row
    would end in a hole."""
    _open(db, 60)
    old = datetime.now(UTC) - timedelta(
        days=settings_store.get_int(db, "offers.sink_after_days") + 1
    )
    stale = select(Offer.id).order_by(Offer.price_santim, Offer.id).offset(8)
    db.execute(update(Offer).where(Offer.id.in_(stale)).values(price_confirmed_at=old))
    _again(db)
    page = _home(others=60)
    assert [len(page[name]) for name in ROWS] == [12, 12, 0]
    assert page["others_total"] == 36
    assert len(set(_shown(page))) == 60


def test_what_cannot_be_ordered_stands_last_and_is_not_counted_among_the_36(
    db: DbSession,
) -> None:
    _open(db, 40)
    gone = list(db.scalars(select(Offer.id).order_by(Offer.price_santim, Offer.id).limit(5)))
    db.execute(update(Inventory).where(Inventory.offer_id.in_(gone)).values(on_hand=0))
    _again(db)
    page = _home()
    # 35 can be ordered: one group, and what is sold out behind all of them. The first page has
    # whole lines, and "Show more" brings the rest.
    assert [page[name] for name in ROWS] == [[], [], []]
    assert (len(page["others"]), page["others_total"]) == (36, 40)
    assert [card["in_stock"] for card in page["others"]] == [True] * 35 + [False]
    assert len(_home(others=48)["others"]) == 40
    # A shop that is away: its goods stay, and every card says when it takes orders again.
    db.execute(update(Seller).values(orders_from=datetime.now(UTC) + timedelta(days=3)))
    _again(db)
    away = _home()
    assert away["others_total"] == 40
    assert {fact["takes_orders"] for fact in away["on_cards"] if fact["price_santim"]} == {False}


def test_what_no_shop_sells_is_not_on_the_home_page(db: DbSession) -> None:
    _open(db, 12)
    one = db.scalar(select(Offer.id).order_by(Offer.id).limit(1))
    db.execute(update(Offer).where(Offer.id == one).values(status="removed"))
    _again(db)
    assert db.scalar(select(func.count()).select_from(SearchDocument)) == 12
    page = _home()
    assert (len(page["others"]), page["others_total"]) == (11, 11)


def test_an_empty_marketplace_and_the_limits_of_the_question(db: DbSession) -> None:
    empty = ApiClient().get("/search/home").json()
    assert empty == {
        "popular": [], "newest": [], "best_prices": [], "others": [], "others_total": 0,
        "on_cards": [],
    }  # fmt: skip
    for others in (-1, 481):
        assert ApiClient().get("/search/home", params={"others": others}).status_code == 422


@pytest.mark.usefixtures("frozen_minute")
def test_the_home_page_is_one_search_of_the_limit_and_leaves_no_trace(db: DbSession) -> None:
    settings_store.set_setting(db, "search.requests_per_ip_per_minute", 10)
    db.commit()
    visitor = ApiClient(ip="203.0.113.79")
    assert [visitor.get("/search/home").status_code for _ in range(10)] == [200] * 10
    refused = visitor.get("/search/home")
    assert (refused.status_code, error_code(refused)) == (429, "rate_limited")
    assert db.scalar(select(func.count()).select_from(SearchQuery)) == 0
