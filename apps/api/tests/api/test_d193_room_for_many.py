"""D-193: the lists that ended without saying so go on, and what is counted for the staff is found by an
index or counted once.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import Engine, event, text
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session as DbSession

from markx.admin import goals, launch
from markx.core.db import get_engine
from markx.offers import reminders
from markx.orders import desk
from markx.orders.models import NOT_DONE, SellerOrderStatus
from tests.bazaar import Bazaar


@pytest.fixture
def bazaar(db: DbSession) -> Bazaar:
    return Bazaar(db)


def test_every_list_can_be_asked_for_more_than_it_showed(bazaar: Bazaar) -> None:
    for path in (
        "/admin/bills", "/admin/orders/problems", "/admin/orders/problems?between_them=true",
        f"/admin/orders/problems?seller_id={bazaar.a_id}", "/admin/data-requests",
        "/admin/data-requests?status=closed", "/admin/dispatch-board", "/admin/catalog/products",
        "/admin/offers/held", "/admin/offers/listings", "/admin/offers/shops-to-call",
        "/admin/sellers", "/admin/sellers/invitations", "/admin/ops/alerts",
    ):  # fmt: skip
        answer = bazaar.staff.get(path, params={"limit": 1_001})
        assert answer.status_code == 200, (path, answer.text)
    for path in ("customers", "wishes", "weekly-reports", "questions?waiting=1001"):
        answer = bazaar.a.get(f"/seller/{bazaar.a_id}/{path}", params={"limit": 50 if "?" in path else 1_001})  # fmt: skip
        assert answer.status_code == 200, (path, answer.text)
    buyer, _ = bazaar.buyer()
    assert buyer.get("/me/notifications", params={"limit": 1_001}).status_code == 200


def test_the_shops_to_call_say_that_there_are_more_whatever_the_reason(
    bazaar: Bazaar, db: DbSession
) -> None:
    from sqlalchemy import func, update

    from markx.sellers.models import Seller

    # Both let orders pass without an answer (D-171): neither is there for its prices.
    db.execute(update(Seller).values(away_since=func.now(), away_by="markx"))
    db.commit()

    def listed(limit: int) -> dict[str, Any]:
        return dict(bazaar.staff.get("/admin/offers/shops-to-call", params={"limit": limit}).json())

    assert (len(listed(1)["shops"]), listed(1)["more"]) == (1, True)
    assert (len(listed(2)["shops"]), listed(2)["more"]) == (2, False)
    assert reminders.SHOPS_SHOWN == 100


# -- what is counted -----------------------------------------------------------------------


def test_the_orders_that_need_somebody_are_among_those_that_are_not_done(db: DbSession) -> None:
    """The desk reads by an index of the orders that are not done: every order that one of its reasons
    can name is in it. Checked for each status there is, paid and not paid."""
    from datetime import UTC, datetime

    conditions = desk._conditions(db, datetime.now(UTC))
    every, named = {status.value for status in SellerOrderStatus}, set()
    for condition in conditions.values():
        for said in condition.compile(dialect=postgresql.dialect()).params.values():
            named |= {str(one) for one in (said if isinstance(said, list) else [said])} & every
    for status in named:
        held = db.scalar(
            text(f"select {NOT_DONE} from (select cast(:s as text) as status, "
                 "cast(null as timestamptz) as paid_at) seller_orders"),
            {"s": status},
        )  # fmt: skip
        assert held is True, status
    assert {"placed", "delivery_failed", "ready", "confirmed", "completed"} <= named


def test_the_desk_finds_them_by_that_index(db: DbSession, migrator_engine: Engine) -> None:
    """PostgreSQL may use an index with a condition only when the question itself says as much. Which way
    it prefers on empty tables depends on when they were last counted: so every other way to the orders
    is taken away, in a transaction that is undone."""
    from datetime import UTC, datetime

    asked: list[tuple[str, Any]] = []

    def note(_c: Any, _cur: Any, statement: str, parameters: Any, *_: Any) -> None:
        asked.append((statement, parameters))

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        desk.how_many_need_somebody(db, datetime.now(UTC))
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)
    db.rollback()
    ((statement, parameters),) = [one for one in asked if "FROM seller_orders" in one[0]]
    with migrator_engine.connect() as connection:
        ways = connection.execute(
            text(
                "select i.indexrelid::regclass::text, c.conname from pg_index i left join "
                "pg_constraint c on c.conindid = i.indexrelid and c.conrelid = i.indrelid "
                "where i.indrelid = 'seller_orders'::regclass"
            )
        ).all()
        assert len(ways) > 3
        for name, constraint in ways:
            if constraint is not None:
                connection.exec_driver_sql(
                    f"alter table seller_orders drop constraint {constraint} cascade"
                )
            elif name != "ix_seller_orders_not_done":
                connection.exec_driver_sql(f"drop index {name}")
        connection.exec_driver_sql("set local enable_seqscan = off")
        plan = connection.exec_driver_sql(f"explain {statement}", parameters).scalars().all()
        connection.rollback()
    assert any("ix_seller_orders_not_done" in line for line in plan), plan


def test_the_page_before_real_customers_goes_through_all_offers_once(
    bazaar: Bazaar, db: DbSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    counted = []
    real = goals.first_goal

    def once(session: DbSession) -> goals.FirstGoal:
        counted.append(1)
        return real(session)

    monkeypatch.setattr(goals, "first_goal", once)
    marks = {mark.number: mark for mark in launch.marks(db)}
    assert len(counted) == 1
    # Both shops trade, and one product stands in both.
    assert [(fact.key, fact.have) for fact in marks[11].facts] == [
        ("shops", 2), ("products", 2), ("neighbourhoods", 1),
    ]  # fmt: skip
    assert [(fact.key, fact.have) for fact in marks[12].facts] == [("orders", 0)]


def test_the_dashboard_counts_the_offers_once(bazaar: Bazaar) -> None:
    asked: list[str] = []

    def note(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
        if "FROM shown" in statement or "product_images" in statement:
            asked.append(statement)

    event.listen(get_engine(), "before_cursor_execute", note)
    try:
        figures = bazaar.staff.get("/admin/dashboard", params={"days": 30}).json()
    finally:
        event.remove(get_engine(), "before_cursor_execute", note)
    assert len(asked) == 1
    assert (figures["live_offers"], figures["products_with_offers"]) == (3, 1)
    assert (figures["offers_per_product"], figures["fresh_price_share"]) == (3.0, 1.0)
