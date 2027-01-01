from __future__ import annotations

import uuid
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey, in_check


class OpsAlert(UUIDPrimaryKey, Base):
    """Something wrong with the running marketplace (blueprint F.12; D-064).

    One open alert per key at a time. An alert opens the first time a check
    finds the problem, is touched on every later check that still finds it,
    and resolves on the first check that no longer does. The founder is told
    when it opens and when it resolves. Rows are kept: they are the record
    of what went wrong and for how long.
    """

    __tablename__ = "ops_alerts"
    __table_args__ = (
        in_check("severity", ("warning", "critical")),
        in_check("source", ("watch", "reconcile")),
        CheckConstraint("occurrences >= 1", name="occurrences_positive"),
        CheckConstraint(
            "resolved_at is null or resolved_at >= first_seen_at", name="resolved_after"
        ),
        Index(
            "uq_ops_alerts_open_key",
            "key",
            unique=True,
            postgresql_where=text("resolved_at is null"),
        ),
        Index("ix_ops_alerts_first_seen", "first_seen_at"),
    )

    key: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    occurrences: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When Telegram last took a message about it, for the alert group (D-162).
    telegram_took_it_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StaffEventKind(StrEnum):
    """What MarkX's staff are told at once (D-146)."""

    SHOP_APPLIED = "shop_applied"
    SHOP_CAME_BACK = "shop_came_back"  # with what was missing
    PROBLEM_REPORTED = "problem_reported"
    DIGITAL_HELP = "digital_help"  # the buyer of a digital product asked MarkX
    # What happens with an order, for the super administrator (D-165).
    ORDER_CAME = "order_came"
    ORDER_UNANSWERED = "order_unanswered"  # its time is nearly over
    ORDER_DECLINED = "order_declined"
    ORDER_EXPIRED = "order_expired"
    ORDER_FAILED = "order_failed"  # the delivery did not work
    ORDER_DONE = "order_done"  # delivered and paid
    # The buyer says that something is wrong; shop and buyer settle it themselves first (D-176, D-212).
    ORDER_PROBLEM = "order_problem"


class StaffEvent(UUIDPrimaryKey, CreatedAt, Base):
    """Something that came in for the staff, written with the change itself (D-146). It
    names the shop, or the order's part, and says nothing about a person."""

    __tablename__ = "staff_events"
    __table_args__ = (
        in_check("kind", StaffEventKind),
        CheckConstraint(
            "(kind in ('shop_applied', 'shop_came_back')) = (seller_order_id is null)",
            name="order_for_an_order",
        ),
        CheckConstraint(
            "(kind = 'order_done') = (number is not null)", name="number_of_a_done_order"
        ),
        # A number is given once; there are as many as the first goal has (D-165).
        Index(
            "uq_staff_events_number",
            "number",
            unique=True,
            postgresql_where=text("number is not null"),
        ),
        Index("ix_staff_events_created_at", "created_at"),
    )

    kind: Mapped[str] = mapped_column(Text, nullable=False)
    seller_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    seller_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("seller_orders.id", ondelete="RESTRICT")
    )
    # The how manieth delivered and paid order it was (D-165).
    number: Mapped[int | None] = mapped_column(Integer)


class StaffNoticeKind(StrEnum):
    AT_ONCE = "at_once"
    DAILY = "daily"
    ORDER = "order"  # one thing that happened with one order (D-165)
    ORDERS_AT_NIGHT = "orders_at_night"
    PEOPLE_REFUSED = "people_refused"  # the first time on a day (D-208)


class StaffNotice(UUIDPrimaryKey, CreatedAt, Base):
    """One message to one member of staff (D-146), or, with `lists` 0, that nothing
    waited for them that morning. `mailed_at`: when the email in place of Telegram was
    given to the mail server, so that it never goes out twice."""

    __tablename__ = "staff_notices"
    __table_args__ = (
        in_check("kind", StaffNoticeKind),
        CheckConstraint("lists >= 0", name="lists_not_negative"),
        Index(
            "uq_staff_notices_daily", "user_id", "day", unique=True,
            postgresql_where=text("kind = 'daily'"),
        ),
        Index(
            "uq_staff_notices_people_refused", "user_id", "day", unique=True,
            postgresql_where=text("kind = 'people_refused'"),
        ),
        Index("ix_staff_notices_user_created", "user_id", "created_at"),
    )  # fmt: skip

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    # The day in Addis Ababa.
    day: Mapped[date] = mapped_column(Date, nullable=False)
    lists: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    mailed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class StaffNoticeEvent(Base):
    """Which message told a member of staff of which event: each event once."""

    __tablename__ = "staff_notice_events"
    __table_args__ = (Index("ix_staff_notice_events_notice_id", "notice_id"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_events.id", ondelete="CASCADE"), primary_key=True
    )
    notice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("staff_notices.id", ondelete="CASCADE"), nullable=False
    )


class PersonRefused(Base):
    """Somebody whom a rule of MarkX sent away on a day in Addis Ababa (D-208), for the count on
    "Today". `who` is a keyed hash of the account, the browser or the address, and of the day: nobody
    can be found by it, and nobody is followed from one day to the next."""

    __tablename__ = "people_refused"
    __table_args__ = (
        CheckConstraint("octet_length(who) = 32", name="who_length"),
        CheckConstraint("times > 0", name="times_positive"),
        CheckConstraint("length(rule) <= 60", name="rule_length"),
        Index("ix_people_refused_last_at", "last_at"),
    )

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    rule: Mapped[str] = mapped_column(Text, primary_key=True)
    who: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    times: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    first_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
