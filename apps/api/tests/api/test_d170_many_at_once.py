"""D-170: many people at the same moment. How often one page asks the database, and how many people
may stand behind one address. Every test here fails on the code before D-170."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session as DbSession

from markx.core import ratelimit, settings_store
from markx.core.config import get_config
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


def test_counting_has_connections_of_its_own(
    bazaar: Bazaar, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every request that counts something gets its answer, however many there are."""
    config = get_config()
    many = config.db_pool_size + config.db_max_overflow
    everybody = threading.Barrier(many)
    count = ratelimit.hit

    def counts_with_the_others(*args: Any, **named: Any) -> int:
        everybody.wait(timeout=20)
        return count(*args, **named)

    monkeypatch.setattr(ratelimit, "hit", counts_with_the_others)

    def search(number: int) -> int:
        phone = ApiClient(ip=f"196.188.121.{number}")
        return int(phone.get("/search", params={"q": "samsung"}).status_code)

    began = time.monotonic()
    with ThreadPoolExecutor(many) as pool:
        assert set(pool.map(search, range(many))) == {200}
    assert time.monotonic() - began < 15
