"""The home page is products from its first line to its last (D-179).

`GET /search/home`: popular, newly added and best prices, then all the other products. While few
can be ordered there is one group with all of them; no product stands twice; no row but the last
one ends in a hole; and "Show more" goes on where the page stopped. A card says what the delivery
of its own offer costs, and each shop's stars stand beside its offer.
"""

from __future__ import annotations

import uuid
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
from markx.trust.models import RatingSummary
from markx.worker.runner import run_once
from tests import market
from tests.bazaar import Bazaar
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
    # The best prices: the cheapest first, and each confirmed by its own shop lately.
    facts = {fact["product_id"]: fact for fact in page["on_cards"]}
    best = [facts[card["product_id"]] for card in page["best_prices"]]
    prices = [fact["price_santim"] for fact in best]
    assert prices == sorted(prices)
    assert all(fact["price_is_fresh"] for fact in best)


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
        "on_cards": [], "zone_code": None,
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


def test_a_card_says_what_the_delivery_of_its_own_total_costs(db: DbSession) -> None:
    """Two ways to Bole for one phone: the courier for 100 birr in three days, the rider for 150
    within a day."""
    bazaar = Bazaar(db)
    db.rollback()
    db.execute(
        update(Offer).where(Offer.id == uuid.UUID(bazaar.b128["id"]))
        .values(delivers_by_partner_courier=True, delivers_by_seller_rider=True)
    )  # fmt: skip
    db.commit()
    rates = f"/admin/delivery/zones/{bazaar.zone['id']}/rates"
    slow = {"method": "partner_courier", "fee_santim": 10_000, "promised_hours": 72}
    assert bazaar.staff.put(rates, json=slow).status_code == 200
    run_once(datetime.now(UTC), jobs=())
    visitor = ApiClient()

    def card(**asked: Any) -> tuple[int, int | None, int]:
        found = visitor.get("/search", params={"lang": "en", "zone": "bole", **asked}).json()
        [fact], [total] = found["on_cards"], found["delivered"]
        return fact["price_santim"], fact["door_fee_santim"], total["total_santim"]

    # The price and the fee on the card add up to the total that it is sorted by.
    assert card() == (1_790_000, 10_000, 1_800_000)
    assert card(max_delivery_hours=24) == (1_790_000, 15_000, 1_805_000)
    # Without a place nothing is said of a delivery.
    [fact] = visitor.get("/search", params={"lang": "en"}).json()["on_cards"]
    assert fact["door_fee_santim"] is None


def test_the_stars_of_each_shop_stand_beside_its_offer(db: DbSession) -> None:
    bazaar = Bazaar(db)
    db.rollback()
    db.add(
        RatingSummary(
            subject_type="seller", subject_id=uuid.UUID(bazaar.b_id), review_count=3,
            rating_sum=13, count_5=1, count_4=2,
        )
    )  # fmt: skip
    db.commit()
    page = ApiClient().get(f"/catalog/products/{bazaar.product['slug']}/offers").json()
    stars = {
        offer["store_name"]: (offer["store_rating_average"], offer["store_rating_count"])
        for offer in page["offers"]
    }
    # As on the shop's own page; a shop without a review has none, and not zero stars.
    assert stars == {"Alpha": (None, 0), "Beta": (4.33, 3)}
