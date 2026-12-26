"""The button "Tell me nothing more of it" and the daily clean-up at the same moment (D-168).

Both change the two rows of an order that is kept in Telegram and by email, and both lock Telegram's
first: neither waits for the other in a circle. It fails on a clean-up that locks in any order.
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from markx.core.db import session_scope
from markx.kept import service as kept
from markx.orders.models import KeptChannel, KeptOrder, Order
from tests.api.test_d108_guest_checkout import _guest_order, _stored
from tests.bazaar import Bazaar

TG = 700_100_301


@pytest.mark.parametrize("email_first", [True, False])
def test_the_button_and_the_clean_up_never_wait_in_a_circle(db: Session, email_first: bool) -> None:
    _, placed = _guest_order(Bazaar(db, stock=20))
    order_id = _stored(db, str(placed["order_code"])).id
    now = datetime.now(UTC)
    ways: list[tuple[KeptChannel, dict[str, object]]] = [
        (KeptChannel.EMAIL, {"email": "guest@example.com", "email_ref": bytes(32)}),
        (KeptChannel.TELEGRAM, {"telegram_id": TG}),
    ]
    with session_scope() as session:
        order = session.get_one(Order, order_id)
        for channel, where in ways if email_first else reversed(ways):
            kept._keep(session, order, channel, "en", now, **where)
    kept_id = db.scalar(select(KeptOrder.id).where(KeptOrder.telegram_id == TG))
    assert kept_id is not None
    db.rollback()

    def clean_up() -> int:
        with session_scope() as session:
            return kept.forget(session, now + timedelta(days=100))

    with ThreadPoolExecutor(1) as pool:
        with session_scope() as session:
            pressed = kept.in_this_telegram(session, kept_id, TG)
            assert pressed is not None
            cleaned = pool.submit(clean_up)
            waiting = text("select count(*) from pg_stat_activity where wait_event_type = 'Lock'")
            until = time.monotonic() + 10
            while not db.scalar(waiting) and time.monotonic() < until:
                db.rollback()
                time.sleep(0.05)
            assert db.scalar(waiting)
            kept.hear_in_telegram(session, pressed, on=False)
        assert cleaned.result(timeout=20) == 2
    db.rollback()
    rows = db.scalars(select(KeptOrder).where(KeptOrder.order_id == order_id)).all()
    assert {(row.telegram_id, row.email, row.stop_reason) for row in rows} == {
        (None, None, "stopped")
    }
