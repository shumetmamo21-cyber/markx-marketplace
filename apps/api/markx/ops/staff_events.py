"""Writing down what came in for MarkX's staff (D-146).

Called in the transaction of the change itself, by the services of shops and orders: so
what is rolled back tells nobody. Who is told, when and how is `ops/staff_news.py`'s.
"""

from __future__ import annotations

import uuid

from sqlalchemy.orm import Session

from markx.ops.models import StaffEvent, StaffEventKind


def note(
    db: Session, kind: StaffEventKind, *, seller_id: uuid.UUID,
    seller_order_id: uuid.UUID | None = None,
) -> None:  # fmt: skip
    db.add(StaffEvent(kind=kind.value, seller_id=seller_id, seller_order_id=seller_order_id))
