"""The one table of the staff area's own: what the founder said of the marks before real
customers (D-162)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, UUIDPrimaryKey, in_check

ITEMS = ("legal", "lawyer", "secrets", "key", "monitor", "devices", "test_data", "wanted")


class LaunchWord(UUIDPrimaryKey, Base):
    """What a super administrator said of a mark that MarkX cannot know, with a note. Taken
    back it stays, so that it can be read later who said what and when."""

    __tablename__ = "launch_words"
    __table_args__ = (
        in_check("item", ITEMS),
        CheckConstraint("length(btrim(note)) between 1 and 300", name="note_given"),
        CheckConstraint(
            "(taken_back_at is null) = (taken_back_by_user_id is null)", name="who_took_it_back"
        ),
        Index(
            "uq_launch_words_one_open", "item", unique=True,
            postgresql_where=text("taken_back_at is null"),
        ),
    )  # fmt: skip

    item: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    said_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    said_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    taken_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    taken_back_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
