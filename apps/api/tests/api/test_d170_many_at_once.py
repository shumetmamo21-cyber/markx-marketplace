"""D-170: many people at the same moment. How often one page asks the database, and how many people
may look around from one address."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session as DbSession

from markx.core import ratelimit, settings_store
from markx.core.db import get_engine
from tests.bazaar import Bazaar
from tests.conftest import ApiClient, error_code
from tests.factories import make_listing


@contextmanager
def _asked() -> Iterator[list[str]]:
    """What is asked of the database meanwhile."""
    seen: list[str] = []

    def note(_conn: Any, _cursor: Any, statement: str, *_: Any) -> None:
        seen.append(statement)

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        yield seen
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db, stock=60)


def test_a_shops_page_asks_no_more_for_more_products(bazaar: Bazaar) -> None:
    page = "/catalog/stores/alpha/offers"
    ApiClient().get(page)
    with _asked() as few:
        shown = ApiClient().get(page).json()
    category = str(bazaar.catalog["phones"])
    for number in range(4):
        make_listing(bazaar.a, bazaar.a_id, category, title_en=f"Phone case {number}")
    with _asked() as many:
        more = ApiClient().get(page).json()
    assert len(more) == len(shown) + 4
    assert len(many) == len(few)
    # The labels are still those of the product's own page.
    labels = {one["variant_label"] for one in more if one["variant_label"]}
    product = ApiClient().get(f"/catalog/products/{bazaar.product['slug']}").json()
    assert labels == {one["label"] for one in product["variants"]}


def test_the_settings_are_read_once_for_a_transaction(db: DbSession) -> None:
    with _asked() as seen:
        for key in ("offers.sink_after_days", "offers.stale_after_days", "billing.due_days"):
            settings_store.get_int(db, key)
    assert len([one for one in seen if "settings" in one]) == 1
    # What is set in it holds at once, and what somebody else sets in the next one.
    settings_store.set_setting(db, "billing.due_days", 20)
    assert settings_store.get_int(db, "billing.due_days") == 20
    db.commit()
    with get_engine().begin() as other:
        other.execute(text("update settings set value = '21' where key = 'billing.due_days'"))
    assert settings_store.get_int(db, "billing.due_days") == 21


def test_fifty_people_behind_one_address_look_around(bazaar: Bazaar) -> None:
    """Six pages of goods and a few letters in the search box for each of them in one minute; and
    there is still an end for one address."""
    phone = ApiClient(ip="196.188.120.7")
    with get_engine().begin() as counted:
        counted.execute(
            text(
                "insert into rate_limit_counters (bucket, window_start, count) select b, "
                "date_trunc('minute', now()) + m * interval '1 minute', n from (values "
                "('search:ip:196.188.120.7', 50 * 6), ('suggest:ip:196.188.120.7', 50 * 12)) "
                "as v (b, n), generate_series(0, 1) as m"
            )
        )
    assert phone.get("/search", params={"q": "samsung"}).status_code == 200
    assert phone.get("/search/shelves").status_code == 200
    assert phone.get("/search/suggest", params={"q": "sam"}).status_code == 200
    with get_engine().begin() as counted:
        counted.execute(text("update rate_limit_counters set count = 5000"))
    refused = phone.get("/search", params={"q": "samsung"})
    assert (refused.status_code, error_code(refused)) == (429, "rate_limited")


def test_counting_has_connections_of_its_own() -> None:
    """What a request counts beside its work takes none of the connections of the requests."""
    ratelimit.hit("test", 10, timedelta(hours=1))  # both sets of connections are open
    with get_engine().connect():
        pass
    taken: list[str] = []

    def of_the_requests(*_: Any) -> None:
        taken.append("one")

    event.listen(get_engine(), "checkout", of_the_requests)
    try:
        before = ratelimit.hit("test", 10, timedelta(hours=1))
        assert ratelimit.hit("test", 10, timedelta(hours=1)) == before + 1
    finally:
        event.remove(get_engine(), "checkout", of_the_requests)
    assert taken == []
