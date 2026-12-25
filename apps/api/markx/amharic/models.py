"""Links for a reader without an account, and what readers said of each text (D-157)."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, LargeBinary, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from markx.core.db import Base, CreatedAt, UUIDPrimaryKey, in_check


class AmharicReaderLink(UUIDPrimaryKey, CreatedAt, Base):
    """A link that opens the texts for reading, and nothing else."""

    __tablename__ = "amharic_reader_links"
    __table_args__ = (
        CheckConstraint("length(btrim(name)) between 1 and 80", name="name_given"),
        CheckConstraint("expires_at > created_at", name="expires_later"),
        CheckConstraint("expires_at <= created_at + interval '60 days'", name="at_most_60_days"),
    )

    # Whom the super administrator gave it to, in their own words.
    name: Mapped[str] = mapped_column(Text, nullable=False)
    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True, nullable=False)
    made_by_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AmharicReading(UUIDPrimaryKey, CreatedAt, Base):
    """What one reader said of one text. A row is never changed but for the founder's
    decision; a reader's newer word about the same text stands in a newer row.

    `text_hash` is made of the Amharic and the English: when a later version of MarkX has
    another text, no row is about it, and it counts as unread again. `better_hash` is the same
    of the better text. Once MarkX has that one the correction is finished for good
    (`live_since`), also when a later version goes back to the older words.
    """

    __tablename__ = "amharic_readings"
    __table_args__ = (
        in_check("verdict", ("right", "better")),
        in_check("decision", ("taken", "left")),
        CheckConstraint(
            "(verdict = 'better') = (better is not null) and "
            "(verdict = 'better') = (better_hash is not null)",
            name="better_has_a_text",
        ),
        CheckConstraint("live_since is null or decision = 'taken'", name="only_taken_is_live"),
        CheckConstraint("(link_id is null) <> (user_id is null)", name="one_reader"),
        CheckConstraint("decision is null or verdict = 'better'", name="only_better_is_decided"),
        CheckConstraint(
            "(decision is null) = (decided_at is null) and "
            "(decision is null) = (decided_by_user_id is null)",
            name="who_decided_and_when",
        ),
        Index("ix_amharic_readings_text", "text_hash", "created_at"),
        Index(
            "uq_amharic_readings_one_taken", "text_hash", unique=True,
            postgresql_where=text("decision = 'taken' and live_since is null"),
        ),
    )  # fmt: skip

    text_hash: Mapped[str] = mapped_column(Text, nullable=False)
    verdict: Mapped[str] = mapped_column(Text, nullable=False)
    better: Mapped[str | None] = mapped_column(Text)
    better_hash: Mapped[str | None] = mapped_column(Text)
    link_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("amharic_reader_links.id", ondelete="RESTRICT")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    decision: Mapped[str | None] = mapped_column(Text)
    decided_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    live_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
