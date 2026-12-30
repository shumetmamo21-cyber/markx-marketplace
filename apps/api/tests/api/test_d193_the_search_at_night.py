"""D-193: the search is written anew once a night, in small pieces, and whatever many products have in
common still reaches it soon.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session as DbSession

from markx.notifications.models import Outbox
from markx.offers.models import Inventory, Offer
from markx.search import service
from markx.search.models import SearchDocument
from markx.worker import jobs as scheduled
from markx.worker.runner import run_once
from tests.api.test_reviews import Bought
from tests.bazaar import Bazaar
from tests.factories import make_offer, make_product

SEARCH_JOBS = tuple(job for job in scheduled.JOBS if job.name.startswith("search.rebuild"))
# Half past midnight, and two in the morning, in Addis Ababa.
BEFORE = datetime(2027, 3, 1, 21, 30, tzinfo=UTC)
AT_TWO = datetime(2027, 3, 1, 23, 0, tzinfo=UTC)


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    market = Bazaar(db)
    for slug in ("one", "two", "three"):
        product = make_product(
            market.staff, market.catalog, slug=f"phone-{slug}", name_en=f"Phone {slug}"
        )
        make_offer(market.a, market.a_id, product["variants"][0]["id"], price_santim=900_000)
    run_once(datetime.now(UTC))
    return market


def _work(now: datetime) -> dict[str, int | None]:
    return {one.name: one.result for one in run_once(now, jobs=SEARCH_JOBS).jobs}


def _spoil(db: DbSession, product_id: str) -> None:
    """Something was forgotten: the entry says another price than the shop."""
    db.rollback()
    db.execute(
        update(SearchDocument)
        .where(SearchDocument.product_id == uuid.UUID(product_id))
        .values(min_price_santim=1, updated_at=SearchDocument.updated_at)
    )
    db.commit()


def _price(db: DbSession, product_id: str) -> int | None:
    db.rollback()
    return db.scalar(
        select(SearchDocument.min_price_santim).where(
            SearchDocument.product_id == uuid.UUID(product_id)
        )
    )


def test_each_entry_is_written_once_a_night_and_not_every_hour(
    bazaar: Bazaar, db: DbSession
) -> None:
    count = db.scalar(select(func.count()).select_from(SearchDocument))
    assert count == 4
    db.execute(update(SearchDocument).values(updated_at=BEFORE - timedelta(hours=8)))
    db.commit()
    mine = bazaar.product["id"]
    _spoil(db, mine)
    assert _work(BEFORE)["search.rebuild_all"] == 0
    assert _price(db, mine) == 1
    assert _work(AT_TWO)["search.rebuild_all"] == 4
    assert _price(db, mine) == 1_790_000
    # The whole day after that it has nothing to do.
    _spoil(db, mine)
    for hours in (2, 6, 12, 21):
        assert _work(AT_TWO + timedelta(hours=hours))["search.rebuild_all"] == 0
    assert _price(db, mine) == 1
    assert _work(AT_TWO + timedelta(hours=24))["search.rebuild_all"] == 4
    assert _price(db, mine) == 1_790_000


def test_the_night_goes_in_pieces_and_ends(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    db.execute(update(SearchDocument).values(updated_at=BEFORE))
    db.commit()
    (job,) = [one for one in SEARCH_JOBS if one.name == "search.rebuild_all"]
    monkeypatch.setattr(service, "PIECE", 3)
    did = [
        scheduled.run_due_jobs(AT_TWO + timedelta(seconds=n), (job,))[0].result for n in range(3)
    ]
    assert did == [3, 1, 0]
    # By time too: one entry is always written, and after so many seconds the next piece comes.
    db.execute(update(SearchDocument).values(updated_at=BEFORE))
    db.commit()
    monkeypatch.setattr(service, "SECONDS_AT_ONCE", 0.0)
    assert scheduled.run_due_jobs(AT_TWO + timedelta(hours=2), (job,))[0].result == 1


def test_a_products_words_that_it_shares_reach_the_search_soon(
    bazaar: Bazaar, db: DbSession
) -> None:
    def text_of(product_id: str) -> str:
        db.rollback()
        found = db.scalar(
            select(SearchDocument.search_text).where(
                SearchDocument.product_id == uuid.UUID(product_id)
            )
        )
        return found or ""

    mine = bazaar.product["id"]
    renamed = bazaar.staff.patch(
        f"/admin/catalog/categories/{bazaar.catalog['phones']}", json={"name_en": "Talking bricks"}
    )
    assert renamed.status_code == 200, renamed.text
    now = datetime.now(UTC)
    assert "bricks" not in text_of(mine)
    done = {one.name: one.result for one in run_once(now + timedelta(minutes=2)).jobs}
    assert done["search.rebuild_older"] == 4
    assert "bricks" in text_of(mine)
    # From which level a shop's goods are shown: nobody finds them any more, and then again.
    for level, count in ((3, 0), (2, 2)):
        db.execute(update(SearchDocument).values(updated_at=now - timedelta(days=1)))
        db.commit()
        bazaar.staff.put("/admin/settings/sellers.min_level_to_publish", json={"value": level})
        now += timedelta(minutes=5)
        run_once(now)
        db.rollback()
        entry = db.get(SearchDocument, uuid.UUID(mine), populate_existing=True)
        assert entry is not None
        assert entry.seller_count == count


def test_a_sale_that_is_complete_counts_in_the_search_at_once(
    bazaar: Bazaar, db: DbSession
) -> None:
    mine = uuid.UUID(bazaar.product["id"])
    db.rollback()
    before = db.scalar(select(SearchDocument.popularity).where(SearchDocument.product_id == mine))
    assert before == 0
    Bought(bazaar, [(bazaar.a128, 2)])
    run_once(datetime.now(UTC), jobs=())
    db.rollback()
    after = db.scalar(select(SearchDocument.popularity).where(SearchDocument.product_id == mine))
    assert after == 2
    assert not db.scalar(select(func.count()).select_from(Outbox).where(Outbox.status == "failed"))


def test_no_piece_repeats_for_ever(bazaar: Bazaar, db: DbSession) -> None:
    """A product that buyers see and that nobody sells has an entry too: else the search would look
    for it again and again."""
    from markx.catalog import visibility
    from markx.catalog.models import Product

    make_product(bazaar.staff, bazaar.catalog, slug="nobody-sells", name_en="Nobody sells it")
    run_once(datetime.now(UTC), jobs=())
    db.execute(delete(SearchDocument))
    db.commit()
    seen = db.scalar(select(func.count()).select_from(Product).where(visibility.shown_to_buyers()))
    assert _work(AT_TWO)["search.rebuild_all"] == seen == 5
    assert db.scalar(select(func.count()).select_from(SearchDocument)) == seen
    assert _work(AT_TWO + timedelta(hours=1))["search.rebuild_all"] == 0


def test_what_can_be_ordered_without_a_shelf_reaches_the_search_at_once(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Made to order, a product can be ordered with nothing on the shelf, and no longer when it is not."""
    mine = uuid.UUID(bazaar.product["id"])
    db.execute(update(Inventory).values(on_hand=0))
    db.commit()
    with db.begin_nested():
        service.rebuild_document(db, mine)
    db.commit()
    for days, found in ((5, True), (None, False)):
        offer = db.get(Offer, uuid.UUID(bazaar.a128["id"]), populate_existing=True)
        assert offer is not None
        offer.made_to_order_days = days
        db.commit()
        run_once(datetime.now(UTC), jobs=())
        db.rollback()
        entry = db.get(SearchDocument, mine, populate_existing=True)
        assert entry is not None
        assert entry.in_stock is found


def test_one_entry_that_cannot_be_written_holds_up_no_other(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    bad = min(db.scalars(select(SearchDocument.product_id)))
    real = service.rebuild_document

    def one_fails(session: DbSession, product_id: uuid.UUID, **more: object) -> None:
        if product_id == bad:
            session.execute(text("select 1 / 0"))
        real(session, product_id, **more)  # type: ignore[arg-type]

    monkeypatch.setattr(service, "rebuild_document", one_fails)
    db.execute(update(SearchDocument).values(updated_at=BEFORE))
    db.commit()
    assert _work(AT_TWO)["search.rebuild_all"] == 4
    assert _work(AT_TWO + timedelta(hours=1))["search.rebuild_all"] == 0
    # What is asked for by day goes on too, and has an end.
    db.execute(update(SearchDocument).values(form=0))
    db.commit()
    assert _work(AT_TWO + timedelta(hours=2))["search.rebuild_older"] == 3
    # And it does not stand in the way of a new name, which is asked for later.
    service.read_soon(db)
    db.commit()
    assert _work(AT_TWO + timedelta(hours=3))["search.rebuild_older"] == 3
    left = db.scalars(select(SearchDocument).where(SearchDocument.updated_at < AT_TWO)).all()
    assert left == []


def test_another_level_is_set_at_once_however_many_goods_there_are(
    bazaar: Bazaar, db: DbSession
) -> None:
    """Whoever changes the setting writes none of the entries: the worker does."""
    before = dict(db.execute(select(SearchDocument.product_id, SearchDocument.updated_at)).all())
    db.rollback()
    bazaar.staff.put("/admin/settings/sellers.min_level_to_publish", json={"value": 3})
    after = dict(db.execute(select(SearchDocument.product_id, SearchDocument.updated_at)).all())
    assert after == before
    assert _work(datetime.now(UTC) + timedelta(minutes=2))["search.rebuild_older"] == 4
    assert _work(datetime.now(UTC) + timedelta(minutes=4))["search.rebuild_older"] == 0
