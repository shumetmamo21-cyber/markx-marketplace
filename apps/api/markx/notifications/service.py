"""Notifications (blueprint D.16, F.9).

The in-app record is written in the same transaction as the change that caused
it. Anything that must leave the server (Telegram, SMS) is queued in the outbox
in that same transaction, so a rolled-back change never sends a message.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from markx.notifications import lines
from markx.notifications.models import Notification, Outbox

TOPIC_PUSH = "notify.push"
# A shop's new order goes in Telegram, to the phone and by email, and not in one of them (D-203).
EVERY_WAY = frozenset({"order.placed_for_seller"})
_OTHER_WAYS = ("phone.news", "email.order_news")


def enqueue(
    db: Session,
    topic: str,
    payload: dict[str, Any],
    *,
    run_after: datetime | None = None,
    line: int | None = None,
) -> Outbox:
    """`line`: where it is not that of its topic (`lines`, D-193)."""
    row = Outbox(topic=topic, payload=payload)
    if line is not None:
        row.line = line
    if run_after is not None:
        row.run_after = run_after
    db.add(row)
    return row


def notify(
    db: Session, user_id: uuid.UUID, template: str, params: dict[str, Any] | None = None
) -> Notification:
    """Tell one person one thing. Messages stay minimal: identifiers and codes,
    never more personal data than the reader already has."""
    notification = Notification(
        user_id=user_id, channel="in_app", template=template, params=params or {}
    )
    db.add(notification)
    db.flush()
    enqueue(
        db, TOPIC_PUSH, {"notification_id": str(notification.id)}, line=lines.of_template(template)
    )  # fmt: skip
    if template in EVERY_WAY:
        for topic in _OTHER_WAYS:
            enqueue(db, topic, {"notification_id": str(notification.id), "deferred": 0})
    return notification


def list_for_user(db: Session, user_id: uuid.UUID, limit: int = 50) -> list[Notification]:
    """The newest first. Messages of one step (a shop declines, another has the
    same thing) carry one time; their ids, made a moment apart, still say which
    was written last (D-124)."""
    return list(
        db.scalars(
            select(Notification)
            .where(Notification.user_id == user_id, Notification.channel == "in_app")
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
        )
    )


def unread_count(db: Session, user_id: uuid.UUID) -> int:
    from sqlalchemy import func

    return int(
        db.scalar(
            select(func.count())
            .select_from(Notification)
            .where(
                Notification.user_id == user_id,
                Notification.channel == "in_app",
                Notification.read_at.is_(None),
            )
        )
        or 0
    )


def mark_all_read(db: Session, user_id: uuid.UUID) -> None:
    db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC), status="read")
    )
