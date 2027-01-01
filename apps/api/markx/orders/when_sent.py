"""What a message says of this very moment is read when it goes out, and not when it was written
(D-192): Telegram or the mail server may have been away for hours meanwhile."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from markx.delivery.models import Shipment
from markx.notifications import texts
from markx.orders import last_days, settling
from markx.orders.models import SellerOrder, SellerOrderStatus
from markx.trust.models import CaseStage, DisputeCase


def as_it_is_now(
    db: Session, template: str, params: Mapping[str, Any], now: datetime
) -> dict[str, Any] | None:
    """What fills the words of this message now; None when it is not true any more."""
    if template in texts.WAITS_FOR_AN_ANSWER:
        until = _answer_until(db, uuid.UUID(str(params["seller_order_id"])))
        if until is None or until <= now:
            return None
        return {**params, "answer_until": until.isoformat()}
    if template in texts.ASKS_THE_SHOP:
        part = db.get(
            SellerOrder, uuid.UUID(str(params["seller_order_id"])), populate_existing=True
        )
        # Answered or over meanwhile: told as before, without a time.
        if part is None or part.status != SellerOrderStatus.PLACED or part.response_deadline <= now:
            return dict(params)
        return {**params, "answer_until": part.response_deadline.isoformat(), "of_an_order": True}
    return last_days.as_it_is_now(db, template, params, now)


def _answer_until(db: Session, part_id: uuid.UUID) -> datetime | None:
    """The day that the page of the order says too."""
    case = db.scalar(
        select(DisputeCase)
        .where(DisputeCase.seller_order_id == part_id)
        .execution_options(populate_existing=True)
    )
    if case is None or case.stage != CaseStage.BUYER:
        return None
    return settling.silent_at(
        case, db.scalar(select(Shipment).where(Shipment.seller_order_id == part_id))
    )
